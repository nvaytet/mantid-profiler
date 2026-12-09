"""`mantidprofiler run`: start a script with Mantid configured for profiling, and profile it."""

import argparse
import json
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from mantidprofiler.mantidprofiler import available_cpus, make_parser, profile

# Runs in the child: set the Mantid config, then run the script as `python script.py args` would
BOOTSTRAP = """
import os, runpy, sys
from mantid.kernel import config
split = sys.argv.index("--")
for setting in sys.argv[1:split]:
    key, value = setting.split("=", 1)
    config[key] = value
sys.argv = sys.argv[split + 1 :]
sys.path[0] = os.path.dirname(os.path.abspath(sys.argv[0]))
runpy.run_path(sys.argv[0], run_name="__main__")
"""

CONFIG = {
    "performancelog.write": "On",
    "CheckMantidVersion.OnStartup": "0",
    "UpdateInstrumentDefinitions.OnStartup": "0",
}


def main(argv):
    parser = make_parser()
    parser.prog += " run"
    parser.add_argument("--out", type=Path, default=Path("."), help="folder for all output files")
    parser.add_argument("--python", default=sys.executable, help="python that runs the script, with Mantid installed")
    parser.add_argument("--config", action="append", default=[], metavar="KEY=VALUE", help="extra Mantid setting")
    parser.add_argument("script", type=Path, help="python script to run")
    parser.add_argument("script_args", nargs=argparse.REMAINDER, help="arguments for the script")
    args = parser.parse_args(argv)

    args.out.mkdir(parents=True, exist_ok=True)
    for name in ("outfile", "infile", "logfile", "diskfile"):
        setattr(args, name, args.out / getattr(args, name))
    args.noclean = True

    config = {**CONFIG, "performancelog.filename": str(args.infile.resolve())}
    config.update(setting.split("=", 1) for setting in args.config)
    settings = [f"{key}={value}" for key, value in config.items()]
    command = [args.python, "-c", BOOTSTRAP, *settings, "--", str(args.script), *args.script_args]

    start_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with open(args.out / "child.log", "w") as log:
        child = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
    args.pid = child.pid
    cpus = None
    profiler_error = None
    try:
        cpus = available_cpus(child.pid)
        profile(args)
    except BaseException as error:
        profiler_error = f"{type(error).__name__}: {error}"
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
        raise
    finally:
        exit_code = child.wait()
        meta = {
            "script": str(args.script),
            "args": args.script_args,
            "exit_code": exit_code,
            "start_utc": start_utc,
            "host": socket.gethostname(),
            "mantid_version": mantid_version(args.python),
            "cpus": cpus,
            "max_threads": max_threads(args.infile),
            "interval_s": args.interval,
            "disk_unit": "GB/s" if args.bytes else "Gb/s",
            "config": config,
        }
        if profiler_error is not None:
            meta["profiler_error"] = profiler_error
        (args.out / "run_meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    return exit_code


def max_threads(timings):
    """Mantid's MultiThreaded.MaxCores, from the MAX_THREAD field of the timings header."""
    try:
        with open(timings) as f:
            return int(f.readline().split()[3])
    except (FileNotFoundError, IndexError, ValueError):
        return None


def mantid_version(python):
    query = "from importlib.metadata import version; print(version('mantid'))"
    result = subprocess.run([python, "-c", query], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None
