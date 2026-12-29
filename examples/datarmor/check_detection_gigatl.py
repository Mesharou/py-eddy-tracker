"""
Progress of an eddy detection run by run_detection_gigatl_array.slurm (Datarmor)

    python3 check_detection_gigatl.py                       # gigatl3 ow run0
    python3 check_detection_gigatl.py gigatl3 ow med0
    watch -n 300 python3 check_detection_gigatl.py          # every 5 minutes

Run it from the folder where the detection was submitted. It only lists files,
reads Slurm logs and asks Slurm for the state of the jobs: nothing is written or
submitted, no conda environment is needed, and it can be used on a login node.

A date is done when its two files (anticyclones and cyclones) are there. The
period and the number of parts are read in the logs (eddy-detection_*.out), or
given by --start, --stop and --nparts. The time left is an estimate, from the
time between the last detections, with as many parts at a time as now.
"""

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta
import getpass
import glob
import heapq
import importlib
import os
import re
import shlex
from statistics import median
import subprocess
import sys
import time
import types

POLARITIES = ("Anticyclonic", "Cyclonic")
JOB = re.compile(
    r"^Job (\d+)(?:_(\d+))? on \S+: (\S+) (\S+) (\S+)(.*?)(?: \(part (\d+) of (\d+)\))?$",
    re.M,
)
ERROR = re.compile(r"error|exception|killed|cancelled|out of memory|oom", re.I)


def load_config(simul, varname):
    """Settings of detection_SIMUL.py for varname, without what it needs to run"""
    here = os.path.dirname(os.path.abspath(__file__))
    sys.dont_write_bytecode = True
    sys.path.insert(0, here)
    stub = types.ModuleType("gigatl_detection")
    stub.main = None
    sys.modules["gigatl_detection"] = stub
    try:
        config = importlib.import_module("detection_" + simul).CONFIG
    except ImportError:
        sys.exit(f"detection_{simul}.py not found in {here}")
    if varname not in config["varnames"]:
        sys.exit(f"{varname} is not in detection_{simul}.py")
    return dict(config, **config["varnames"][varname])


def to_date(text):
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H", "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass
    sys.exit(f"date {text} isn't YYYY-MM-DD or YYYY-MM-DDTHH")


def split_dates(start, stop, period, nparts):
    """Dates of each part, same split as split_period in gigatl_detection.py"""
    nb = -(-(stop - start) // period)
    per_part = -(-nb // nparts)
    dates = [start + k * period for k in range(nb)]
    return [dates[k * per_part : (k + 1) * per_part] for k in range(nparts)]


def read_logs(pattern, simul, varname, run):
    """Logs of this run, from the oldest to the last job"""
    logs = list()
    for filename in glob.glob(pattern):
        with open(filename, errors="replace") as f:
            m = JOB.search(f.read(20000))
        if m is None or m.group(3, 4, 5) != (simul, varname, run):
            continue
        job, task, _, _, _, options, part, nparts = m.groups()
        logs.append(
            dict(
                filename=filename,
                job=int(job),
                task=task,
                options=options.strip(),
                part=int(part or 0),
                nparts=int(nparts or 1),
                mtime=os.path.getmtime(filename),
            )
        )
    return sorted(logs, key=lambda log: log["job"])


def last_error(filename):
    with open(filename, "rb") as f:
        f.seek(max(os.path.getsize(filename) - 4000, 0))
        lines = f.read().decode(errors="replace").replace("\r", "\n").splitlines()
    lines = [line.strip() for line in lines if line.strip()]
    errors = [line for line in lines if ERROR.search(line)]
    return (errors or lines or [""])[-1][:150]


def slurm(*command):
    """Lines given by a Slurm command, None if it doesn't answer"""
    try:
        out = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            universal_newlines=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.splitlines() if out.returncode == 0 else None


def queue(job_name):
    """{(job, task): (state, seconds before the time limit)} of jobs in the queue"""
    lines = slurm(
        "squeue", "-h", "-r", "-u", getpass.getuser(), "-n", job_name,
        "-o", "%F|%K|%T|%L",
    )  # fmt: skip
    if lines is None:
        return None
    jobs = dict()
    for line in lines:
        job, task, state, left = line.strip().split("|")
        m = re.match(r"(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+)$", left)
        if m:
            d, h, mn, s = (int(x or 0) for x in m.groups())
            left = ((d * 24 + h) * 60 + mn) * 60 + s
        else:
            left = None
        jobs[int(job), task if task.isdigit() else None] = state, left
    return jobs


def final_states(logs):
    """{(job, task): state} of ended jobs"""
    names = {
        (f"{log['job']}_{log['task']}" if log["task"] else str(log["job"])): (
            log["job"],
            log["task"],
        )
        for log in logs
    }
    if not names:
        return dict()
    lines = slurm(
        "sacct", "-n", "-P", "-X", "-j", ",".join(names), "--format=JobID,State"
    )
    states = dict()
    for line in lines or ():
        name, state = line.split("|")[:2]
        if name in names and state:
            states[names[name]] = state.split()[0]
    return states


def list_files(folder, period_dates):
    """{label: {polarity: {date: time of the file}}} of detections in folder"""
    name = re.compile(r"(Anticyclonic|Cyclonic)_(.+)_(\d{10})\.nc$")
    files = defaultdict(lambda: {p: dict() for p in POLARITIES})
    expected = set(period_dates)
    with os.scandir(folder) as entries:
        for entry in entries:
            m = name.match(entry.name)
            if m is None:
                continue
            date = datetime.strptime(m.group(3), "%Y%m%d%H")
            info = entry.stat()
            if date in expected and info.st_size > 0:
                files[m.group(2)][m.group(1)][date] = info.st_mtime
    return files


def duration(seconds):
    minutes = int(round(seconds / 60))
    if minutes < 60:
        return f"{minutes} min"
    if minutes < 48 * 60:
        return f"{minutes // 60} h {minutes % 60:02}"
    return f"{minutes / 1440:.1f} days"


def ranges(numbers):
    """0-3,7 from [0, 1, 2, 3, 7]"""
    out = list()
    for n in sorted(numbers):
        if out and out[-1][1] == n - 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ",".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def date_ranges(dates, period):
    out = list()
    for date in sorted(dates):
        if out and date - out[-1][1] == period:
            out[-1][1] = date
        else:
            out.append([date, date])
    return out


def steps(dates, done):
    """Seconds between the end of consecutive detections of a part"""
    times = sorted(done[d] for d in dates if d in done)
    return [b - a for a, b in zip(times, times[1:]) if b - a > 1]


def main():
    parser = argparse.ArgumentParser(description="Progress of an eddy detection")
    parser.add_argument("simul", nargs="?", default="gigatl3")
    parser.add_argument("varname", nargs="?", default="ow")
    parser.add_argument("run", nargs="?", default="run0")
    parser.add_argument("--start", help="default: the one of the logs, or settings")
    parser.add_argument("--stop", help="end date, excluded")
    parser.add_argument("--nparts", type=int, help="default: the one of the logs, or 48")
    parser.add_argument("--job-name", default="eddy-detection")
    parser.add_argument(
        "--missing", action="store_true", help="list all dates to do, by period"
    )
    args = parser.parse_args()
    now = time.time()

    config = load_config(args.simul, args.varname)
    period = config["detection_period"]
    logs = read_logs(args.job_name + "_*.out", args.simul, args.varname, args.run)
    options = logs[-1]["options"] if logs else ""
    given = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    given.add_argument("--start")
    given.add_argument("--stop")
    given = given.parse_known_args(shlex.split(options))[0]
    start, stop = args.start or given.start, args.stop or given.stop
    start = to_date(start) if start else config.get("start")
    stop = to_date(stop) if stop else config.get("stop")
    if start is None or stop is None:
        sys.exit("no default period, give --start and --stop")
    nparts = args.nparts or (logs[-1]["nparts"] if logs else 48)
    parts = split_dates(start, stop, period, nparts)
    dates = [d for part in parts for d in part]

    folder = os.path.join(args.varname, args.run)
    if not os.path.isdir(folder):
        sys.exit(f"no folder {folder} here: run it where the detection was submitted")
    files = list_files(folder, dates)
    label = max(files, key=lambda k: sum(map(len, files[k].values())), default=None)
    found = files[label] if label else {p: dict() for p in POLARITIES}
    a, c = (found[p] for p in POLARITIES)
    done = {d: max(a[d], c[d]) for d in a if d in c}

    print(f"{folder}  {label or '(no detection yet)'}  {datetime.now():%Y-%m-%d %H:%M}")
    print(f"{start:%Y-%m-%d %H:%M} to {stop:%Y-%m-%d %H:%M} (excluded), {nparts} parts")
    if len(files) > 1:
        others = ", ".join(sorted(set(files) - {label}))
        print(f"WARNING other detections in this folder, not counted: {others}")
    ratio = len(done) / len(dates)
    bar = "#" * int(40 * ratio)
    print(f"\n[{bar:<40}] {100 * ratio:.1f} %   {len(done)} of {len(dates)} dates")
    if len(a) != len(done) or len(c) != len(done):
        print(f"anticyclones: {len(a)}, cyclones: {len(c)}")

    # State of each part, from its last job
    jobs = queue(args.job_name)
    part_logs = defaultdict(list)
    for log in logs:
        if log["nparts"] == nparts:
            part_logs[log["part"]].append(log)
    known = {log["job"] for log in logs}
    todo = {k: [d for d in part if d not in done] for k, part in enumerate(parts)}
    states, limits, current = dict(), dict(), dict()
    unseen = set()
    for (job, task), (state, left) in (jobs or dict()).items():
        k = int(task or 0)
        if state in ("RUNNING", "COMPLETING"):
            for log in part_logs[k]:
                if (log["job"], log["task"]) == (job, task):
                    states[k], limits[k], current[k] = "running", left, log
        elif k < nparts and states.get(k) != "running":
            # A waiting job has no log: other tasks of the same job tell its run
            if job not in known:
                unseen.add(job)
            states[k] = "waiting"
    ended = [
        part_logs[k][-1]
        for k in todo
        if todo[k] and k not in states and part_logs[k]
    ]
    finals = final_states(ended) if jobs is not None else dict()
    for k in todo:
        if not todo[k]:
            states[k] = "done"
        elif k not in states:
            if jobs is None:
                states[k] = "unknown"
            else:
                states[k] = "stopped" if part_logs[k] else "not submitted"

    by_state = defaultdict(list)
    for k, state in sorted(states.items()):
        by_state[state].append(k)
    print()
    for state in ("done", "running", "waiting", "stopped", "not submitted", "unknown"):
        if by_state[state]:
            print(f"{state:>13}: {len(by_state[state]):3} parts  {ranges(by_state[state])}")
    if jobs is None:
        print("WARNING squeue doesn't answer: states of the jobs are unknown")
    if unseen:
        print(
            f"NOTE job(s) {', '.join(map(str, sorted(unseen)))} without any log yet: "
            "assumed to be for this run"
        )

    # Time of one detection: last ones of the running parts, else of all parts
    recent = [s for k in by_state["running"] for s in steps(parts[k], done)[-10:]]
    recent = recent or [s for part in parts for s in steps(part, done)[-10:]]
    each = median(recent) if recent else None

    warnings = list()
    ends = list()
    if by_state["running"]:
        print("\n part      done   last date        s/date   left")
    for k in by_state["running"]:
        own = steps(parts[k], done)[-10:]
        speed = median(own) if own else each
        nb = len(parts[k]) - len(todo[k])
        last = max((d for d in parts[k] if d in done), default=None)
        idle = now - current[k]["mtime"]  # the log is written at each date
        text = f" {k:4}  {nb:4}/{len(parts[k]):<4} "
        text += f"{last:%Y-%m-%d %Hh}" if last else f"{'-':14}"
        if speed:
            left = len(todo[k]) * speed - min(idle, speed)
            ends.append(left)
            text += f"   {speed:6.0f}   {duration(left)}"
            if limits[k] is not None and left > limits[k]:
                warnings.append(
                    f"part {k} will reach its time limit (in {duration(limits[k])}) "
                    f"with ~{(left - limits[k]) / speed:.0f} dates to do"
                )
            if idle > max(4 * speed, 3600):
                warnings.append(
                    f"part {k} has written nothing for {duration(idle)}: "
                    f"see {current[k]['filename']}"
                )
        print(text)

    if by_state["stopped"]:
        print("\nStopped parts")
        for k in by_state["stopped"]:
            log = part_logs[k][-1]
            state = finals.get((log["job"], log["task"]), "")
            print(f" {k:4}  {len(todo[k])} dates to do  {state}  {log['filename']}")
            print(f"       {last_error(log['filename'])}")

    if warnings:
        print()
        for text in warnings:
            print("WARNING", text)

    if args.missing and len(done) < len(dates):
        print("\nDates to do")
        for first, last in date_ranges([d for d in dates if d not in done], period):
            nb = (last - first) // period + 1
            print(f"  {first:%Y-%m-%d %Hh} to {last:%Y-%m-%d %Hh}  ({nb})")

    print()
    waiting = by_state["waiting"]
    if len(done) == len(dates):
        print("Detection complete: tracking and networks can be submitted")
    elif each and ends:
        # Waiting parts start when a running one ends
        heap = list(ends)
        heapq.heapify(heap)
        latest = max(ends)
        for k in waiting:
            end = heapq.heappop(heap) + len(todo[k]) * each
            heapq.heappush(heap, end)
            latest = max(latest, end)
        end = datetime.now() + timedelta(seconds=latest)
        print(
            f"Running and waiting parts: about {duration(latest)} left, until "
            f"{end:%Y-%m-%d %H:%M}, with {len(ends)} parts at a time and "
            f"{duration(each)} per date"
        )
    elif waiting:
        print("No running part to estimate the time left")

    again = by_state["stopped"] + by_state["not submitted"]
    if again:
        command = f"{args.simul} {args.varname} {args.run} {options}".strip()
        if nparts == 1:
            script = "sbatch run_detection_gigatl.slurm"
        else:
            script = (
                f"sbatch --array={ranges(again)} --export=ALL,NPARTS={nparts} "
                "run_detection_gigatl_array.slurm"
            )
        print(f"To run the {len(again)} stopped or not submitted part(s):")
        print(f"  {script} {command}")
        reasons = Counter(finals.values())
        if "OUT_OF_MEMORY" in reasons:
            print("  (add --mem=96G or more after sbatch: some ran out of memory)")


if __name__ == "__main__":
    main()
