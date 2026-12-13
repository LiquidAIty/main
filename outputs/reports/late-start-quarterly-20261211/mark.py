"""Run the repository-owned quarterly paper study from its research directory."""
# Entity: Trading
# Relationship: Invokes the Python rails quarterly study CLI with the initialized study's reports and retained inputs.

from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'apps/python-models'))
from app.python_models import quarterly_paper_study as study


if __name__=='__main__':
    study.main()
