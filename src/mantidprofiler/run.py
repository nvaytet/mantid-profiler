"""`mantidprofiler run`: start a script with Mantid configured for profiling, and profile it."""

import argparse
import subprocess
import sys
from pathlib import Path

from mantidprofiler.mantidprofiler import make_parser, profile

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
    command = [sys.executable, "-c", BOOTSTRAP, *settings, "--", str(args.script), *args.script_args]

    with open(args.out / "child.log", "w") as log:
        child = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
    args.pid = child.pid
    profile(args)
    return child.wait()
