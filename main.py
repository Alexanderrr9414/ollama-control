#!/usr/bin/env python3
"""Main executable entrypoint for Ollama Control."""

from __future__ import annotations

import sys

from ollama_control.cli import main

if __name__ == "__main__":
    sys.exit(main())
