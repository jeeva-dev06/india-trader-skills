"""Repository integrity + an end-to-end paper run through the real skill scripts."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import ROOT, make_bars

SKILLS = sorted(p for p in (ROOT / "skills").iterdir() if p.is_dir())
EXPECTED = {"ind-trader", "ind-regime", "ind-screener", "ind-analyst", "ind-smartmoney", "ind-news",
            "ind-technical", "ind-plan", "ind-timemachine", "ind-budget", "ind-risk", "ind-broker"}


def frontmatter(text: str) -> dict:
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert m, "SKILL.md must start with YAML frontmatter"
    out, key = {}, None
    for line in m.group(1).splitlines():
        if re.match(r"^[a-z-]+:", line):
            key, _, val = line.partition(":")
            out[key] = val.strip()
        elif key:
            out[key] += " " + line.strip()
    return out


def test_twelve_skills_present():
    assert {p.name for p in SKILLS} == EXPECTED


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.name)
def test_skill_md_valid(skill):
    text = (skill / "SKILL.md").read_text(encoding="utf-8")
    fm = frontmatter(text)
    assert fm["name"] == skill.name
    assert len(fm["description"]) > 80 and "Use when" in fm["description"]
    for ref in re.findall(r"skills/([a-z-]+)/scripts/([a-z_]+\.py)", text):
        assert (ROOT / "skills" / ref[0] / "scripts" / ref[1]).exists(), ref
    assert list((skill / "scripts").glob("*.py")), "every skill ships a deterministic script"


@pytest.mark.parametrize("script", sorted((ROOT / "skills").glob("*/scripts/*.py")), ids=lambda p: p.parent.parent.name)
def test_script_help_runs(script):
    r = subprocess.run([sys.executable, str(script), "--help"], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr


def test_files_under_500_lines():
    for p in list(ROOT.glob("shared/**/*.py")) + list(ROOT.glob("skills/**/*")) + list(ROOT.glob("tests/*.py")):
        if p.is_file():
            assert len(p.read_text(encoding="utf-8").splitlines()) < 500, p


def test_no_secrets_or_dash_suffix_in_repo():
    bad = re.compile(r"(\.NS|\.BO)\b.*replace\(\s*['\"]\.['\"]\s*,\s*['\"]-['\"]")
    for p in ROOT.glob("shared/**/*.py"):
        assert not bad.search(p.read_text(encoding="utf-8")), p


def run(script: str, *args, env) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ROOT / script), *args], capture_output=True,
                          text=True, cwd=ROOT, env=env, encoding="utf-8")


def test_fno_sizing_never_guesses_a_lot(tmp_home):
    env = {**os.environ, "INDIA_TRADER_HOME": str(tmp_home), "PYTHONIOENCODING": "utf-8"}
    plan = {"symbol": "RELIANCE", "side": "BUY", "style": "swing", "segment": "FUT",
            "entry": {"price": 100.0}, "stop": {"price": 95.0}, "targets": [{"price": 110.0}]}
    path = tmp_home / "outputs" / "plan.json"
    for extra, message in (({}, "needs expiry"), ({"expiry": "2026-12-29"}, "verified_lot_sizes")):
        path.write_text(json.dumps(plan | extra), encoding="utf-8")
        r = run("skills/ind-budget/scripts/size.py", "plan", env=env)
        assert r.returncode != 0 and message in r.stderr, r.stdout + r.stderr


def test_mcp_example_servers():
    servers = json.loads((ROOT / ".mcp.json.example").read_text(encoding="utf-8"))["mcpServers"]
    chrome = servers.pop("chrome-devtools")
    assert [chrome["command"], *chrome["args"]] == [
        "cmd", "/c", "npx", "-y", "chrome-devtools-mcp@latest", "--autoConnect"]
    assert {k: v["url"] for k, v in servers.items()} == {
        "groww": "https://mcp.groww.in/mcp",
        "nse-bhavcopy": "https://mcp.nseindia.in/bhavcopy/cm/mcp",
        "cm-market": "https://mcp.nseindia.in/cmmkt/mcp"}


def test_browser_tools_always_ask_and_keys_are_denied():
    perms = json.loads((ROOT / "agent-settings.json.example").read_text(encoding="utf-8"))["permissions"]
    assert "allow" not in perms
    for tool in ("click", "fill", "fill_form", "evaluate_script", "navigate_page"):
        assert f"mcp__chrome-devtools__{tool}" in perms["ask"]
    for tool in ("press_key", "type_text"):
        assert f"mcp__chrome-devtools__{tool}" in perms["deny"]


def test_end_to_end_paper(tmp_home):
    env = {**os.environ, "INDIA_TRADER_HOME": str(tmp_home), "PYTHONIOENCODING": "utf-8"}
    bars = make_bars(320)
    # a 20-day breakout on volume: a real setup, with no resistance above to cap the targets
    top = max(b["high"] for b in bars) * 1.01
    bars[-1].update(close=round(top, 2), high=round(top * 1.002, 2), volume=400000.0)
    f = tmp_home / "cache_bars.json"
    f.write_text(json.dumps(bars), encoding="utf-8")

    r = run("skills/ind-technical/scripts/mtf.py", "TESTCO", "--file", str(f), env=env)
    assert r.returncode == 0, r.stderr
    r = run("skills/ind-plan/scripts/plan.py", "build", "TESTCO", env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    plan = json.loads((tmp_home / "outputs" / "plan.json").read_text(encoding="utf-8"))
    entry = plan["entry"]["price"]

    snap = {"TESTCO": {"ltp": entry, "prev_close": entry, "circuit_band_pct": 20, "mcap_cr": 50000,
                       "avg_traded_value_cr": 100, "sector": "TEST", "surveillance": []}}
    (tmp_home / "outputs" / "market_snapshot.json").write_text(json.dumps(snap), encoding="utf-8")

    r = run("skills/ind-budget/scripts/size.py", "plan", env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    r = run("skills/ind-risk/scripts/check.py", env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PASS" in r.stdout

    r = run("skills/ind-broker/scripts/broker.py", "show", env=env)
    assert "1 READY of 1" in r.stdout, r.stdout + r.stderr
    r = run("skills/ind-broker/scripts/broker.py", "approve", "--index", "1", "--reply", "yes to all", env=env)
    assert r.returncode == 1 and "Not recorded" in r.stderr
    r = run("skills/ind-broker/scripts/broker.py", "execute", "--index", "1", env=env)
    assert r.returncode == 1 and "not APPROVED" in r.stderr
    r = run("skills/ind-broker/scripts/broker.py", "approve", "--index", "1", "--reply", "yes", env=env)
    assert r.returncode == 0, r.stderr
    r = run("skills/ind-broker/scripts/broker.py", "execute", "--index", "1", env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads(r.stdout)["status"] == "filled"
    ledger = json.loads((tmp_home / "paper_ledger.json").read_text(encoding="utf-8"))
    assert ledger["positions"]["TESTCO"]["qty"] > 0

    # The same order again is a duplicate of one already placed today -> BLOCK.
    r = run("skills/ind-risk/scripts/check.py", env=env)
    assert r.returncode == 1 and "already placed today" in r.stdout

    r = run("skills/ind-trader/scripts/status.py", env=env)
    assert r.returncode == 0 and json.loads(r.stdout)["broker_mode"] == "paper"
