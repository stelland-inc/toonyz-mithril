"""A build process that never ends (``test_rc4_shot_record_v2_build.py``): it says who it is, then sleeps."""

import os
import time
from pathlib import Path

if __name__ == "__main__":
    Path(os.environ["STUCK_BUILD_PID"]).write_text(str(os.getpid()))
    time.sleep(600)
