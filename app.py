"""Root Streamlit entrypoint for RupeeRadar Personal Finance Analytics.

Allows deploying ``app.py`` directly from the repository root (both locally via
``streamlit run app.py`` and on Streamlit Community Cloud) while delegating to the
canonical application module at :mod:`src.ui.app`.
"""

from __future__ import annotations

import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from src.ui.app import main  # noqa: E402

if __name__ == "__main__":
    main()
