"""唤醒率测试驱动：让音箱进入监听，按固定节奏在电脑上播放唤醒词，然后把设备端结果拉回来。

时间对齐不依赖两台机器的系统时钟——设备端整段录音和检测事件用的是同一个单调时钟，
所以分析时以「录音里出现的声音起点」为准去找检测事件即可（见 analyze.py）。

用法:
    python run_trials.py --condition near --trials 20 --interval 6
    python run_trials.py --condition noise --trials 20 --interval 6 --noise pink_snr10.wav
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
ADB = os.path.join(ROOT, "01-工具", "platform-tools", "adb.exe")
PKG = "com.xiaochen.kwstest"
ACT = f"{PKG}/.MainActivity"
MODEL_DIR = "/sdcard/xiaochen/kws-model"
DEV_FILES = f"/sdcard/Android/data/{PKG}/files"
CLIP_DIR = os.path.join(HERE, "clips")
DATA_DIR = os.path.join(HERE, "data")
LOG_TAG = "XCHEN_KWS"


def adb(*args, timeout=120, check=False, cwd=None):
    r = subprocess.run([ADB, *args], capture_output=True, timeout=timeout, cwd=cwd)
    if check and r.returncode != 0:
        raise RuntimeError(f"adb {' '.join(args)} 失败: {r.stderr.decode('utf-8', 'ignore')}")
    return r


def ensure_device():
    out = adb("devices", check=True).stdout.decode("utf-8", "ignore")
    lines = [l for l in out.splitlines() if l.strip() and "List of devices" not in l]
    if not lines:
        raise SystemExit("没有找到已连接的设备，先确认 adb devices 能看到 X08E")
    state = lines[0].split()[-1]
    if state != "device":
        raise SystemExit(f"设备状态是 {state}，不是 device（可能没授权或正在重启）")
    return lines[0].split()[0]


def clip_duration(path):
    with wave.open(path, "rb") as w:
        return w.getnframes() / float(w.getframerate())


def clock_offset_ms():
    """测一次「设备墙钟 - 电脑墙钟」，单位毫秒。

    取 adb 调用前后的中点，抵消进程往返开销（约几十毫秒）。
    设备端和电脑端都没走 NTP 对时，所以必须实测这个偏移。
    设备不在线时返回 None（远场测试拔线期间就会这样）。
    """
    try:
        t0 = time.time() * 1000.0
        r = adb("shell", "date +%s%3N", timeout=20)
        t1 = time.time() * 1000.0
        dev = int(r.stdout.decode("utf-8", "ignore").strip())
        return dev - (t0 + t1) / 2.0
    except (ValueError, subprocess.TimeoutExpired, OSError):
        return None


def pick_clips(spec, trials):
    """按 --clips 给定的顺序循环取素材；不给就自动轮换所有素材。"""
    if spec:
        names = [s.strip() for s in spec.split(",") if s.strip()]
        paths = []
        for n in names:
            p = os.path.join(CLIP_DIR, n if n.endswith(".wav") else n + ".wav")
            if not os.path.exists(p):
                raise SystemExit(f"找不到素材: {p}")
            paths.append(p)
    else:
        paths = sorted(os.path.join(CLIP_DIR, f) for f in os.listdir(CLIP_DIR)
                       if f.endswith(".wav"))
        if not paths:
            raise SystemExit("clips 目录是空的，先跑 gen_clips.py")
    play = [paths[i % len(paths)] for i in range(trials)]
    return [os.path.splitext(os.path.basename(p))[0] for p in paths], play


def play_wav_blocking(path):
    import winsound
    winsound.PlaySound(path, winsound.SND_FILENAME)


def pick_device_files(stamp, max_skew_sec=300):
    """按会话时间戳找设备上对应的那对 CSV/WAV。

    不能只取「最新文件」——两次测试之间如果又跑了一轮，最新文件就属于别人了。
    stamp 形如 20261123-204245；客户端启动后几秒才建文件，所以按最近邻匹配。
    """
    from datetime import datetime
    listing = adb("shell", f"ls {DEV_FILES}").stdout.decode("utf-8", "ignore").split()
    target = datetime.strptime(stamp, "%Y%m%d-%H%M%S")
    best = {}
    for name in listing:
        if not name.startswith("kws-") or not (name.endswith(".csv") or name.endswith(".wav")):
            continue
        try:
            ts = datetime.strptime(name[4:19], "%Y%m%d-%H%M%S")
        except ValueError:
            continue
        skew = abs((ts - target).total_seconds())
        if skew > max_skew_sec:
            continue
        ext = name[-4:]
        if ext not in best or skew < best[ext][0]:
            best[ext] = (skew, name)
    csv_name = best.get(".csv", (0, None))[1]
    wav_name = best.get(".wav", (0, None))[1]
    return csv_name, wav_name


def save_manifest(session_dir, manifest):
    with open(os.path.join(session_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)


def pull_results(session_dir, stamp=None):
    os.makedirs(session_dir, exist_ok=True)
    if stamp:
        latest_csv, latest_wav = pick_device_files(stamp)
    else:
        listing = adb("shell", f"ls {DEV_FILES}").stdout.decode("utf-8", "ignore").split()
        csvs = sorted(f for f in listing if f.endswith(".csv"))
        wavs = sorted(f for f in listing if f.endswith(".wav"))
        latest_csv = csvs[-1] if csvs else None
        latest_wav = wavs[-1] if wavs else None
    if not latest_csv:
        raise SystemExit("设备上没有找到 CSV 结果")
    # adb pull 建不了含中文的本地路径，所以切到目标目录、只用裸文件名
    adb("pull", f"{DEV_FILES}/{latest_csv}", "session.csv", check=True, cwd=session_dir)
    if latest_wav:
        adb("pull", f"{DEV_FILES}/{latest_wav}", "session.wav", check=True, cwd=session_dir)
    return latest_csv, latest_wav


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--condition", required=True,
                    help="条件标签，如 quiet/near/far/noise")
    ap.add_argument("--trials", type=int, default=20)
    ap.add_argument("--interval", type=float, default=6.0, help="两次播放的间隔秒数")
    ap.add_argument("--clips", default=None, help="逗号分隔的素材 id，缺省轮换全部")
    ap.add_argument("--noise", default=None, help="同时播放的噪音 WAV（可选）")
    ap.add_argument("--src", default="mic", choices=["mic", "vr", "vc"])
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--tag", default="")
    ap.add_argument("--cooldown-ms", type=int, default=2500)
    ap.add_argument("--device-noise", default=None,
                    help="让音箱自己循环播放这个文件（设备上的路径），制造干扰")
    ap.add_argument("--noise-gain", type=float, default=0.6)
    ap.add_argument("--prep-sec", type=int, default=0,
                    help="就绪后先等这么多秒再开始播放，留时间拔线、挪位置")
    ap.add_argument("--wait-replug-sec", type=int, default=0,
                    help="播放完后等设备重新连上 adb 的最长秒数")
    args = ap.parse_args()

    ensure_device()
    adb("root")
    time.sleep(0.6)
    adb("wait-for-device")

    all_clips, play_list = pick_clips(args.clips, args.trials)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    name = f"{stamp}-{args.condition}" + (f"-{args.tag}" if args.tag else "")
    session_dir = os.path.join(DATA_DIR, name)
    os.makedirs(session_dir, exist_ok=True)

    duration = int(args.trials * args.interval + args.prep_sec + 25)
    manifest = {
        "condition": args.condition,
        "trials": args.trials,
        "interval": args.interval,
        "src": args.src,
        "threads": args.threads,
        "noise": args.noise,
        "device_noise": args.device_noise,
        "noise_gain": args.noise_gain,
        "cooldown_ms": args.cooldown_ms,
        "prep_sec": args.prep_sec,
        "clip_pool": all_clips,
        "play_order": [os.path.basename(p) for p in play_list],
        "started": stamp,
    }

    print(f"[1/4] 清日志并启动客户端（计划 {args.trials} 次，间隔 {args.interval}s，"
          f"时长 {duration}s）")
    off0 = clock_offset_ms()
    manifest["clock_offset_ms_start"] = round(off0, 1) if off0 is not None else None
    if off0 is None:
        raise SystemExit("测不到设备时钟（adb date 失败），检查设备是否在线")
    manifest["pc_epoch_ms_start"] = time.time() * 1000.0
    adb("logcat", "-c")
    adb("shell", "am", "force-stop", PKG)
    time.sleep(1)
    start_args = [
        "shell", "am", "start", "-S", "-n", ACT,
        "--es", "modelDir", MODEL_DIR,
        "--ei", "durationSec", str(duration),
        "--es", "src", args.src,
        "--ei", "threads", str(args.threads),
        "--ei", "cooldownMs", str(args.cooldown_ms),
    ]
    if args.device_noise:
        start_args += ["--es", "noiseFile", args.device_noise,
                       "--ef", "noiseGain", str(args.noise_gain)]
    adb(*start_args)

    # 等模型加载完再开始播放，否则前几次会打在加载窗口里
    print("[2/4] 等待模型就绪…")
    ready = False
    for _ in range(60):
        time.sleep(0.5)
        log = adb("logcat", "-d", "-s", f"{LOG_TAG}:*").stdout.decode("utf-8", "ignore")
        if "STREAM_OK" in log:
            ready = True
            break
        if "ERROR" in log and "model_load" in log:
            raise SystemExit("模型加载失败，看 logcat: " + log[-2000:])
    if not ready:
        raise SystemExit("等不到 STREAM_OK，客户端可能没起来")
    time.sleep(1.2)

    if args.prep_sec > 0:
        print(f"\n>>> 现在可以拔掉数据线、把电脑搬到目标位置。"
              f"{args.prep_sec} 秒后自动开始播放 <<<\n")
        time.sleep(args.prep_sec)

    print(f"[3/4] 开始播放 {len(play_list)} 次")
    trials = []
    noise_proc = None
    if args.noise:
        noise_proc = start_noise(args.noise)
    t_session = time.time()
    try:
        for i, clip in enumerate(play_list, 1):
            t0 = time.time() - t_session
            pc_epoch_ms = time.time() * 1000.0
            play_wav_blocking(clip)
            trials.append({"n": i, "clip": os.path.basename(clip),
                           "pc_t": round(t0, 3),
                           "pc_epoch_ms": round(pc_epoch_ms, 1)})
            print(f"    #{i:<3d} {os.path.basename(clip):28s} @ {t0:6.2f}s")
            # PlaySound 是阻塞的，elapsed 里已经包含了播放时长
            slack = args.interval - (time.time() - t_session - t0)
            if slack > 0:
                time.sleep(slack)
    finally:
        if noise_proc:
            noise_proc.terminate()

    manifest["trials_detail"] = trials
    # 先落盘一次：万一后面拉结果失败（比如线还没插回来），试次信息不会丢
    save_manifest(session_dir, manifest)

    print("[4/4] 等会话收尾并拉取结果")
    # 等 durationSec 到点，客户端自己停
    remaining = duration - (time.time() - t_session) + 3
    if remaining > 0:
        time.sleep(remaining)

    if args.wait_replug_sec > 0:
        print(f"\n>>> 请把数据线插回来，最多等 {args.wait_replug_sec} 秒 <<<")
        wait_for_device(args.wait_replug_sec)

    off_end = clock_offset_ms()
    if off_end is None:
        off_end = manifest.get("clock_offset_ms_start")
        print("    （测不到设备时钟，沿用开测前的偏移）")
    manifest["clock_offset_ms_end"] = round(off_end, 1) if off_end is not None else None
    manifest["pc_epoch_ms_end"] = time.time() * 1000.0

    try:
        latest_csv, latest_wav = pull_results(session_dir, stamp)
    except SystemExit as e:
        print(f"\n拉取结果失败：{e}")
        print(f"试次信息已保存到 {os.path.join(session_dir, 'manifest.json')}，"
              f"插回线后可用 pull_only.py 补齐")
        return 2
    manifest["device_csv"] = latest_csv
    manifest["device_wav"] = latest_wav
    save_manifest(session_dir, manifest)

    log_path = os.path.join(session_dir, "logcat.txt")
    with open(log_path, "wb") as f:
        f.write(adb("logcat", "-d", "-s", f"{LOG_TAG}:*").stdout)

    # 顺手记一下 CPU 占用：KWS 常驻监听时的功耗是产品化要关心的
    try:
        cpu = adb("shell", "dumpsys cpuinfo").stdout.decode("utf-8", "ignore")
        with open(os.path.join(session_dir, "cpuinfo.txt"), "w", encoding="utf-8") as f:
            for line in cpu.splitlines():
                if "kwstest" in line or "TOTAL" in line:
                    f.write(line + "\n")
    except Exception:      # noqa: BLE001
        pass

    print(f"\n结果目录: {session_dir}")
    try:
        import analyze
        analyze.report(os.path.join(session_dir, "session.wav"),
                       os.path.join(session_dir, "session.csv"),
                       title=f"{args.condition} / {args.src} / {args.trials} trials")
    except FileNotFoundError as e:
        print(f"（自动分析跳过：{e}）")
    return 0


def wait_for_device(timeout_sec):
    """等拔掉的数据线重新插上：轮询 adb devices，直到设备回到 device 状态。"""
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            out = adb("devices", timeout=20).stdout.decode("utf-8", "ignore")
        except Exception:      # noqa: BLE001  adb 可能因为设备消失而报错
            out = ""
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[-1] == "device":
                print(f"    设备已连回: {parts[0]}")
                adb("wait-for-device", timeout=60)
                time.sleep(1.0)
                return True
        time.sleep(2.0)
    raise SystemExit("等不到设备重新连接，请检查数据线后重试")


def start_noise(path):
    """后台循环播放噪音文件（在电脑上播，配合 --noise 用）。"""
    import subprocess as sp
    if not os.path.exists(path):
        raise SystemExit(f"找不到噪音文件: {path}")
    ps = (
        "Add-Type -AssemblyName presentationCore;"
        "$p=New-Object System.Windows.Media.MediaPlayer;"
        f"$p.Open([uri]'{path}');$p.Play();"
        "while($true){Start-Sleep -Seconds 1;"
        f"if(-not $p.Position.TotalSeconds -lt 0){{$p.Position=[TimeSpan]::Zero;$p.Play()}}}}"
    )
    return sp.Popen(["powershell", "-NoProfile", "-Command", ps])


if __name__ == "__main__":
    sys.exit(main())
