# -*- coding: utf-8 -*-
"""M48T58 编程器 稳定性测试（硬件在环，命令行，结果落盘）

模式（--mode）：
  link     通信压测：每轮 PING + GET_STATUS + READ_RTC + 读整片(8192B) 与基线比对
           加 --write-loop：每轮写整片测试图案再读回比对（会覆盖芯片，结束时自动写回原数据）
  rtc      走时稳定性：每秒读一次时钟，查非法/停走/倒退/跳变，最小二乘算相对主机的漂移 ppm
  fuzz     协议健壮性：坏 CRC / 未知命令 / LEN=0 / LEN 超限 / 截断帧 / 随机字节，
           每轮再用 80 个 0x00 冲掉半帧 + PING 验证设备没死、没卡住
  reset    上电/复位稳定性：用 ST-Link(openocd) reset run N 次，每次复位后必须 PING 通
  upgrade  串口升级循环：N 次「boot→擦→写→CRC→跳回 app」，验证 bootloader 可重复升级
  hold     掉电保持（需要人拨 K1 断电，两阶段）：
             hold --stage a   备份 SRAM → 写测试图案 + 把 RTC 设成当前时间
             （把 K1 拨到断开，等 X 分钟/小时，再拨回接通）
             hold --stage b   读回 SRAM 对比图案、看 RTC 走时是否连续，然后恢复原 SRAM
  all      短组合：link 50 + fuzz 300 + rtc 30s + reset 3 + upgrade 1

例子：
  ./.venv/bin/python stability_test.py --mode link --rounds 200
  ./.venv/bin/python stability_test.py --mode link --rounds 500 --write-loop
  ./.venv/bin/python stability_test.py --mode rtc --seconds 3600
  ./.venv/bin/python stability_test.py --mode fuzz --rounds 2000
  ./.venv/bin/python stability_test.py --mode reset --rounds 50
  ./.venv/bin/python stability_test.py --mode upgrade --rounds 5
  ./.venv/bin/python stability_test.py --mode all
  ./.venv/bin/python stability_test.py --mode hold --stage a
  ./.venv/bin/python stability_test.py --mode hold --stage b

退出码：0 = 全过，1 = 有失败。日志写在 stability_logs/stability_<时间>.log。
"""

import argparse
import base64
import datetime
import json
import math
import os
import random
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from m48_protocol import (  # noqa: E402
    M48Device, ProtocolError, list_serial_ports, MEM_SIZE, SRAM_SIZE,
    rtc_to_datetime, datetime_to_rtc, crc16_ccitt, SOF1, SOF2, BOOT_TAG,
)

HOLD_FILE = os.path.join(HERE, "stability_hold.json")
DEFAULT_IMAGE = os.path.normpath(os.path.join(
    HERE, "..", "firmware", ".pio", "build", "gd32f103c8", "firmware.bin"))


# ------------------------------------------------------------------ 小工具
class Log:
    def __init__(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.f = open(path, "w", encoding="utf-8")
        self.t0 = time.time()
        self.path = path

    def __call__(self, msg):
        line = f"[{time.time() - self.t0:8.1f}s] {msg}"
        print(line, flush=True)
        self.f.write(line + "\n")
        self.f.flush()

    def close(self):
        self.f.close()


def find_port():
    for p in list_serial_ports():
        low = p.lower()
        if "usbserial" in low or "wchusb" in low or "usbmodem" in low:
            return p
    return ""


def connect(port, log):
    dev = M48Device()
    p = port or find_port()
    if not p:
        raise SystemExit("没找到串口，用 --port 指定（Mac 形如 /dev/cu.usbserial-xxx）")
    info = dev.open(p, 115200)
    log(f"已连接 {p} · {info}")
    return dev


def reconnect(dev, log):
    port = dev.port
    dev.close()
    time.sleep(0.3)
    for _ in range(5):
        try:
            info = dev.open(port, 115200)
            log(f"重连成功 {port} · {info}")
            return True
        except Exception:
            time.sleep(0.5)
    log(f"重连失败 {port}")
    return False


def _pct(vals, q):
    if not vals:
        return 0.0
    s = sorted(vals)
    i = min(len(s) - 1, int(math.ceil(q * len(s))) - 1)
    return s[max(0, i)]


def _stats(times):
    if not times:
        return "无数据"
    return (f"n={len(times)} 平均={statistics.mean(times):.3f}s "
            f"p50={_pct(times, 0.5):.3f}s p99={_pct(times, 0.99):.3f}s "
            f"max={max(times):.3f}s")


# ------------------------------------------------------------------ link
def run_link(dev, args, log, stop=None, progress=None):
    rounds = args.rounds
    errors = 0
    times = []
    base = None
    orig = None
    if args.write_loop:
        orig = dev.read_mem(0, SRAM_SIZE)
        log(f"write-loop：已备份芯片 SRAM {len(orig)} 字节（结束会写回）")

    for i in range(1, rounds + 1):
        if stop and stop():
            log("  （已手动停止）")
            if args.write_loop and orig is not None:
                try:
                    dev.write_mem(0, orig)
                    log(f"已写回原 SRAM：verify diff={dev.verify(0, orig)}")
                except Exception as e:
                    log(f"写回原 SRAM 失败: {e}")
            return None
        t0 = time.time()
        try:
            v, _sz = dev.ping()
            st = dev.status()
            dev.read_rtc()
            if not st["present"]:
                raise ProtocolError("status 报芯片不在位")
            if args.write_loop:
                pat = bytes(((a * 17 + i * 7) & 0xFF) for a in range(SRAM_SIZE))
                dev.write_mem(0, pat)
                got = dev.read_mem(0, SRAM_SIZE)
                if got != pat:
                    n = sum(1 for a, b in zip(got, pat) if a != b)
                    raise ProtocolError(f"写读回不一致 {n} 字节")
            else:
                mem = dev.read_mem(0, MEM_SIZE)
                if base is None:
                    base = bytes(mem[:SRAM_SIZE])
                elif mem[:SRAM_SIZE] != base:
                    n = sum(1 for a, b in zip(mem[:SRAM_SIZE], base) if a != b)
                    raise ProtocolError(f"SRAM 内容与基线不同 {n} 字节")
            times.append(time.time() - t0)
        except Exception as e:
            errors += 1
            log(f"第 {i}/{rounds} 轮失败: {e}")
            try:
                dev.ser.reset_input_buffer()
            except Exception:
                pass
            if not reconnect(dev, log):
                break
        if i % max(1, rounds // 10) == 0 or i == rounds:
            log(f"link 进度 {i}/{rounds}，失败 {errors}，{_stats(times)}")
        if progress:
            progress(i, rounds)

    if args.write_loop and orig is not None:
        try:
            dev.write_mem(0, orig)
            diff = dev.verify(0, orig)
            log(f"写回原 SRAM：verify diff={diff}" + ("" if diff == 0 else "（写回不完整！）"))
            if diff:
                errors += 1
        except Exception as e:
            errors += 1
            log(f"写回原 SRAM 失败: {e}")

    log(f"== link 结果：{rounds} 轮，失败 {errors}，{_stats(times)} ==")
    return errors == 0


# ------------------------------------------------------------------ rtc
def run_rtc(dev, args, log, stop=None, progress=None):
    """每秒采一次。检查：BCD 合法 / 时间在走 / 不倒退 / 不跳变；算漂移 ppm。"""
    seconds = args.seconds
    sample_every = max(1.0, float(args.interval))
    samples = []          # (host_epoch, chip_epoch)
    anomalies = 0
    last_chip = None
    last_host = None
    t_end = time.time() + seconds
    n = 0

    while time.time() < t_end:
        if stop and stop():
            log("  （已手动停止）")
            return None
        try:
            host = time.time()
            r = dev.read_rtc()
            dt = rtc_to_datetime(r)
            if dt is None:
                anomalies += 1
                log(f"样本：时钟 BCD 非法 {r}")
            else:
                chip = dt.timestamp()
                samples.append((host, chip))
                n += 1
                if last_chip is not None:
                    dchip = chip - last_chip
                    dhost = host - last_host
                    if dchip < 0:
                        anomalies += 1
                        log(f"异常：芯片时间倒退 {dchip:.0f}s（{dt}）")
                    elif dchip > dhost + 3:
                        anomalies += 1
                        log(f"异常：芯片时间跳变 {dchip:.0f}s（宿主间隔 {dhost:.1f}s，{dt}）")
                    elif dhost > 10 and dchip == 0:
                        anomalies += 1
                        log(f"异常：芯片时间停在 {dt}（宿主已过 {dhost:.0f}s）")
                last_chip, last_host = chip, host
                if n % 60 == 0:
                    log(f"rtc 采样 {n} 个，最近 {dt:%H:%M:%S}，异常 {anomalies}")
                if progress:
                    progress(int(time.time() - (t_end - seconds)), seconds)
        except Exception as e:
            anomalies += 1
            log(f"rtc 采样失败: {e}")
            try:
                dev.ser.reset_input_buffer()
            except Exception:
                pass
            if not reconnect(dev, log):
                break
        time.sleep(sample_every)

    ppm = None
    duration = (samples[-1][0] - samples[0][0]) if len(samples) >= 2 else 0.0
    if len(samples) >= 10 and duration >= 3600:
        # 最小二乘：chip = a + b*host，b-1 就是相对主机的漂移。
        # 芯片时间只有 1 秒分辨率（±0.5s 量化），时长太短算出来的 ppm 没意义，
        # 所以至少 1 小时才给漂移值（12 小时更准）。
        xs = [s[0] for s in samples]
        ys = [s[1] for s in samples]
        mx = sum(xs) / len(xs)
        my = sum(ys) / len(ys)
        den = sum((x - mx) ** 2 for x in xs)
        if den > 0:
            b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den
            ppm = (b - 1.0) * 1e6
    if ppm is not None:
        log(f"== rtc 结果：{n} 个样本，异常 {anomalies}，采样 {duration:.0f}s，"
            f"相对主机漂移 {ppm:+.1f} ppm（≈ {ppm * 86.4:+.0f} 秒/天） ==")
    else:
        off = (samples[-1][1] - samples[-1][0]) if samples else 0.0
        log(f"== rtc 结果：{n} 个样本，异常 {anomalies}，采样 {duration:.0f}s，"
            f"末尾主机-芯片时间差 {off:+.0f}s；"
            f"漂移 ppm 需要 ≥1 小时才估（1s 量化，时长越久越准） ==")
    return anomalies == 0


# ------------------------------------------------------------------ fuzz
def _mk_frame(cmd, payload, bad_crc=False):
    body = bytes([len(payload) + 1, cmd]) + payload
    crc = crc16_ccitt(body) ^ (0x0100 if bad_crc else 0)
    return bytes([SOF1, SOF2]) + body + crc.to_bytes(2, "little")


def _rand_noise(rnd, n):
    out = bytearray()
    while len(out) < n:
        b = rnd.randrange(256)
        if b == SOF1 and len(out) and out[-1] == SOF2:
            b = 0x00
        out.append(b)
    return bytes(out)


def run_fuzz(dev, args, log, stop=None, progress=None):
    rounds = args.rounds
    rnd = random.Random(20261214)
    errors = 0
    t0 = time.time()

    for i in range(1, rounds + 1):
        if stop and stop():
            log("  （已手动停止）")
            return None
        try:
            k = i % 6
            if k == 0:      # 坏 CRC（合法命令头，CRC 错 → 固件应该丢掉、不回包）
                junk = _mk_frame(0x02, b"\x00\x00\x00\x10", bad_crc=True)
            elif k == 1:    # 未知命令（正确 CRC → 应回 ERR 0xFF）
                junk = _mk_frame(0x40 + rnd.randrange(0x30), bytes(rnd.randrange(256) for _ in range(rnd.randrange(4))))
            elif k == 2:    # LEN = 0
                junk = bytes([SOF1, SOF2, 0x00, 0x01, 0x00, 0x00, 0x00])
            elif k == 3:    # LEN 超上限
                junk = bytes([SOF1, SOF2, 0xFF]) + bytes(rnd.randrange(256) for _ in range(5))
            elif k == 4:    # 截断帧（只发半帧）
                junk = bytes([SOF1, SOF2, 0x05, 0x03, 0x00, 0x00])
            else:           # 纯随机噪声（避开 AA55 序列）
                junk = _rand_noise(rnd, 24)

            dev.ser.write(junk)
            # 80 个 0x00 把固件可能停在半帧里的状态机冲回帧头（LEN 上限 69）
            dev.ser.write(b"\x00" * 80)
            dev.ser.flush()
            time.sleep(0.005)
            try:
                dev.ser.reset_input_buffer()
            except Exception:
                pass

            ok = False
            last = ""
            for _try in range(3):
                try:
                    dev.ping()
                    ok = True
                    break
                except ProtocolError as e:
                    last = str(e)
                    try:
                        dev.ser.reset_input_buffer()
                    except Exception:
                        pass
                    time.sleep(0.02)
            if not ok:
                errors += 1
                log(f"fuzz 第 {i} 轮（第 {k} 类）之后设备不响应: {last}")
                if not reconnect(dev, log):
                    break
            elif i % 50 == 0:
                # 偶尔确认读功能还正常
                dev.read_mem(0, 16)
                dev.read_rtc()
        except Exception as e:
            errors += 1
            log(f"fuzz 第 {i} 轮异常: {e}")
        if progress:
            progress(i, rounds)

    log(f"== fuzz 结果：{rounds} 轮畸形帧，设备失联/无响应 {errors} 次，用时 {time.time() - t0:.1f}s ==")
    return errors == 0


# ------------------------------------------------------------------ reset
def _find_openocd():
    base = os.path.expanduser("~/.platformio/packages/tool-openocd")
    ocd = os.path.join(base, "bin", "openocd")
    scr = os.path.join(base, "openocd", "scripts")
    if os.path.exists(ocd) and os.path.isdir(scr):
        return ocd, scr
    return None, None


def run_reset(dev, args, log, stop=None, progress=None):
    ocd, scr = _find_openocd()
    if not ocd:
        log("找不到 openocd（~/.platformio/packages/tool-openocd），reset 模式跳过")
        return False
    rounds = args.rounds
    errors = 0
    times = []
    for i in range(1, rounds + 1):
        if stop and stop():
            log("  （已手动停止）")
            return None
        t0 = time.time()
        try:
            subprocess.run(
                [ocd, "-s", scr, "-f", "interface/stlink.cfg", "-f", "target/stm32f1x.cfg",
                 "-c", "init", "-c", "reset run", "-c", "exit"],
                capture_output=True, text=True, timeout=30)
            time.sleep(0.15)
            ok = False
            last = ""
            for _ in range(10):
                try:
                    v, _sz = dev.ping()
                    ok = True
                    break
                except ProtocolError as e:
                    last = str(e)
                    try:
                        dev.ser.reset_input_buffer()
                    except Exception:
                        pass
                    time.sleep(0.1)
            if ok:
                dev.read_rtc()
                dev.read_mem(0, 16)
                times.append(time.time() - t0)
            else:
                errors += 1
                log(f"第 {i} 次复位后 PING 不通: {last}")
        except Exception as e:
            errors += 1
            log(f"第 {i} 次复位异常: {e}")
        if i % max(1, rounds // 10) == 0 or i == rounds:
            log(f"reset 进度 {i}/{rounds}，失败 {errors}，{_stats(times)}")
        if progress:
            progress(i, rounds)

    log(f"== reset 结果：{rounds} 次复位，失败 {errors}，{_stats(times)} ==")
    return errors == 0


# ------------------------------------------------------------------ upgrade
def run_upgrade(dev, args, log, stop=None, progress=None):
    path = args.image or DEFAULT_IMAGE
    if not os.path.exists(path):
        log(f"找不到固件文件 {path}")
        return False
    image = open(path, "rb").read()
    log(f"固件 {path}（{len(image)} 字节），升级 {args.rounds} 轮")
    fails = 0
    times = []
    for i in range(1, args.rounds + 1):
        if stop and stop():
            log("  （已手动停止）")
            return None
        t0 = time.time()
        try:
            ver = dev.upgrade_firmware(image)
            time.sleep(0.2)
            v2, _ = dev.ping()
            if BOOT_TAG in ver or BOOT_TAG in v2:
                raise ProtocolError(f"升级后还在 bootloader：{ver} / {v2}")
            dev.read_mem(0, 64)
            dev.read_rtc()
            times.append(time.time() - t0)
            log(f"第 {i} 轮升级成功：{ver}，用时 {times[-1]:.1f}s")
        except Exception as e:
            fails += 1
            log(f"第 {i} 轮升级失败: {e}")
            try:
                dev.ser.reset_input_buffer()
            except Exception:
                pass
        if progress:
            progress(i, args.rounds)
    log(f"== upgrade 结果：{args.rounds} 轮，失败 {fails}，{_stats(times)} ==")
    return fails == 0


def run_all(dev, log, stop=None, progress=None):
    """短组合冒烟：fuzz 300 + link 50 + rtc 30s + reset 3 + upgrade 1。
    返回 {名字: True/False}；被手动停止返回 None。"""
    steps = [
        ("fuzz", lambda: run_fuzz(dev, argparse.Namespace(rounds=300), log, stop=stop)),
        ("link", lambda: run_link(dev, argparse.Namespace(rounds=50, write_loop=False), log, stop=stop)),
        ("rtc", lambda: run_rtc(dev, argparse.Namespace(seconds=30, interval=1.0), log, stop=stop)),
        ("reset", lambda: run_reset(dev, argparse.Namespace(rounds=3), log, stop=stop)),
        ("upgrade", lambda: run_upgrade(dev, argparse.Namespace(rounds=1, image=""), log, stop=stop)),
    ]
    results = {}
    for idx, (name, fn) in enumerate(steps):
        if stop and stop():
            log("  （已手动停止）")
            return None
        if progress:
            progress(idx, len(steps))
        r = fn()
        if r is None:
            return None
        results[name] = r
    if progress:
        progress(len(steps), len(steps))
    log("all 汇总：" + "，".join(f"{k}={'过' if v else '失败'}" for k, v in results.items()))
    return results


# ------------------------------------------------------------------ hold（掉电保持，两阶段）
def run_hold(dev, args, log):
    if args.stage == "a":
        orig = dev.read_mem(0, SRAM_SIZE)
        rtc0 = dev.read_rtc()
        now = datetime.datetime.now()
        # 测试图案：地址混杂 + 固定标记 + 写完时间
        pat = bytearray(((a * 29 + 0x5A) & 0xFF) for a in range(SRAM_SIZE))
        mark = b"PWRHOLD-" + now.strftime("%Y%m%d-%H%M%S").encode()
        pat[0x0400:0x0400 + len(mark)] = mark
        dev.write_mem(0, bytes(pat))
        diff = dev.verify(0, bytes(pat))
        if diff:
            log(f"写入测试图案后校验不一致 {diff} 字节，中止")
            dev.write_mem(0, orig)
            return False
        dev.write_rtc(datetime_to_rtc(now))
        time.sleep(0.1)
        dev.set_stop(False)
        time.sleep(1.2)
        r1 = dev.read_rtc()
        state = {
            "orig_sram_b64": base64.b64encode(orig).decode(),
            "orig_rtc": rtc0,
            "host_epoch": time.time(),
            "pattern_b64": base64.b64encode(bytes(pat)).decode(),
            "written_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        }
        with open(HOLD_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f)
        log("测试图案已写入（校验通过），RTC 已设为当前时间并启动振荡。")
        log(f"状态存到 {HOLD_FILE}")
        log("现在把 K1 拨到断开（ZIF 断电，芯片靠电池维持），等你要的时间后拨回接通，")
        log("再运行：stability_test.py --mode hold --stage b")
        return True

    # stage b
    if not os.path.exists(HOLD_FILE):
        log(f"没有 {HOLD_FILE}，先跑 --mode hold --stage a")
        return False
    state = json.load(open(HOLD_FILE, encoding="utf-8"))
    pat = base64.b64decode(state["pattern_b64"])
    elapsed = time.time() - state["host_epoch"]

    mem = dev.read_mem(0, SRAM_SIZE)
    bad = sum(1 for a, b in zip(mem, pat) if a != b)
    ok_data = (bad == 0)
    log(f"掉电后读回 SRAM：{SRAM_SIZE - bad}/{SRAM_SIZE} 字节一致"
        + ("" if ok_data else f"（{bad} 字节不对）"))

    ok_rtc = False
    dt = rtc_to_datetime(dev.read_rtc())
    if dt is None:
        log("掉电后时钟数据非法")
    else:
        # 单次读的 RTC 精度只有 1 秒：写时刻到今天差多少秒应 ≈ elapsed（容差 ±3s + 1s 读抖动）
        chip_epoch = dt.timestamp()
        delta = chip_epoch - state["host_epoch"]
        log(f"掉电前写入时刻：{state['written_at']}；现在芯片时间：{dt:%Y-%m-%d %H:%M:%S}；"
            f"主机已过 {elapsed:.0f}s，芯片走过约 {delta:.0f}s")
        ok_rtc = abs(delta - elapsed) <= 4

    if args.restore:
        try:
            orig = base64.b64decode(state["orig_sram_b64"])
            dev.write_mem(0, orig)
            diff = dev.verify(0, orig)
            log(f"恢复原 SRAM：verify diff={diff}")
        except Exception as e:
            log(f"恢复原 SRAM 失败: {e}")
            ok_data = False

    passed = ok_data and ok_rtc
    log(f"== hold 结果：SRAM 保持={'通过' if ok_data else '失败'}，"
        f"RTC 掉电走时={'通过' if ok_rtc else '失败'}（断电 {elapsed:.0f}s） ==")
    return passed


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description="M48T58 编程器稳定性测试")
    ap.add_argument("--mode", default="all",
                    choices=["link", "rtc", "fuzz", "reset", "upgrade", "hold", "all"])
    ap.add_argument("--port", default="")
    ap.add_argument("--rounds", type=int, default=50)
    ap.add_argument("--seconds", type=int, default=60, help="rtc 模式总时长（秒）")
    ap.add_argument("--interval", type=float, default=1.0, help="rtc 采样间隔（秒）")
    ap.add_argument("--write-loop", action="store_true", help="link 模式每轮整片写+读回（会覆盖芯片，自动恢复）")
    ap.add_argument("--image", default="", help="upgrade 模式的固件 bin")
    ap.add_argument("--stage", default="a", choices=["a", "b"], help="hold 模式的阶段")
    ap.add_argument("--no-restore", dest="restore", action="store_false", help="hold stage b 不恢复原 SRAM")
    ap.add_argument("--log", default="")
    args = ap.parse_args()

    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    log_path = args.log or os.path.join(HERE, "stability_logs", f"stability_{args.mode}_{ts}.log")
    log = Log(log_path)
    log(f"=== M48T58 稳定性测试 mode={args.mode} ===")
    log(f"参数：{vars(args)}")

    dev = connect(args.port, log)
    ok = True
    try:
        if args.mode == "link":
            ok = run_link(dev, args, log)
        elif args.mode == "rtc":
            ok = run_rtc(dev, args, log)
        elif args.mode == "fuzz":
            ok = run_fuzz(dev, args, log)
        elif args.mode == "reset":
            ok = run_reset(dev, args, log)
        elif args.mode == "upgrade":
            ok = run_upgrade(dev, args, log)
        elif args.mode == "hold":
            ok = run_hold(dev, args, log)
        else:   # all：短组合
            res = run_all(dev, log)
            ok = bool(res) and all(res.values())
    finally:
        try:
            dev.close()
        except Exception:
            pass

    log(f"=== 总结：{'全部通过' if ok else '有失败项，见上面日志'}；日志 {log_path} ===")
    log.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
