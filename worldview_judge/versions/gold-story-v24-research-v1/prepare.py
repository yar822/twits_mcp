from pathlib import Path
from worldview_judge.experiments import prepare_cli

def main():
    prepare_cli(Path(__file__).resolve().parent)

if __name__ == "__main__": main()
