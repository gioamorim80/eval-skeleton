"""Command entry point: `python -m eval_skeleton.modules.tasksets.validate <file>`."""

import sys

from eval_skeleton.modules.tasksets.core.validate import main

if __name__ == "__main__":
    sys.exit(main())
