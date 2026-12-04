import re
import subprocess
from pathlib import Path


def test_scheduler_uses_literal_shell_block_with_valid_syntax():
    compose = (Path(__file__).resolve().parents[3] / "docker-compose.yml").read_text()
    scheduler = compose.split("\n  scheduler:", 1)[1]
    command = re.search(r"^      - \|-\n((?: {8}[^\n]*\n|\n)+)", scheduler, re.MULTILINE)
    assert command, "Keep shell comments on separate lines using a literal YAML block."
    script = "\n".join(line[8:] for line in command[1].splitlines()).replace("$$", "$")
    result = subprocess.run(["sh", "-n"], input=script, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert "football-edge update-odds" in script
