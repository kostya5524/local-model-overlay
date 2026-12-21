"""Local llama.cpp discovery and control. No proxy and no prompt content collected."""
from __future__ import annotations
import json
import os
import re
import subprocess
import time
import urllib.request
from dataclasses import dataclass, asdict
from pathlib import Path

import psutil
from agent_tasks import read_opencode_task

ROOT = Path(__file__).resolve().parent
LOCAL = Path(os.environ.get('LOCALAI_HOME', 'C:/LocalAI'))
MODELS = Path(os.environ.get('LOCALAI_MODELS', 'C:/Models'))
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_cpu_primed = False


def hardware_stats():
    global _cpu_primed
    cpu = psutil.cpu_percent(interval=None)
    memory = psutil.virtual_memory()
    result = dict(cpu=cpu if _cpu_primed else None, ram=memory.percent,
                  ram_used=memory.total-memory.available, ram_total=memory.total,
                  gpu=None, vram_used=None, vram_total=None)
    _cpu_primed = True
    try:
        query = subprocess.run(['nvidia-smi',
            '--query-gpu=utilization.gpu,memory.used,memory.total',
            '--format=csv,noheader,nounits'], capture_output=True, text=True,
            timeout=2, creationflags=subprocess.CREATE_NO_WINDOW)
        if query.returncode == 0:
            # On a multi-GPU PC, report the most memory-occupied adapter as one unit.
            rows = []
            for line in query.stdout.splitlines():
                values = line.split(',')
                if len(values) == 3:
                    rows.append(tuple(float(value.strip()) for value in values))
            if rows:
                gpu, used, total = max(rows, key=lambda row: row[1])
                result.update(gpu=gpu, vram_used=used, vram_total=total)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return result


@dataclass
class Profile:
    key: str
    name: str
    model: str
    port: int
    script: str = ''


def option(args, name, default=''):
    for i, arg in enumerate(args):
        if arg == name and i + 1 < len(args):
            return args[i + 1]
        if arg.startswith(name + '='):
            return arg.split('=', 1)[1]
    return default


def friendly(name):
    low = name.lower()
    if 'qwen4-35b' in low:
        return 'Qwen4 35B'
    if ('qwen3.5' in low or 'qwen35' in low) and '9b' in low:
        return 'Qwen3.5 9B'
    if 'gemma' in low and '26' in low:
        return 'Gemma 4 26B'
    return Path(name).stem.replace('-00001-of-00002', '')


def discover_profiles(local=LOCAL, models=MODELS):
    profiles = []
    for script in sorted(local.glob('start-*.ps1'), key=lambda p: (len(p.stem), p.name)):
        # Extra variants (e.g. longchat) are preserved but not duplicate model entries.
        text = script.read_text(encoding='utf-8-sig')
        variables = dict(re.findall(r"\$(\w+)\s*=\s*'([^']*)'", text))
        model = variables.get('model', '')
        joined = re.search(r"\$model\s*=\s*Join-Path\s+\$(\w+)\s+'([^']+)'", text)
        if joined:
            model = str(Path(variables.get(joined[1], '')) / joined[2])
        port = re.search(r'--port\s+(\d+)', text)
        alias = re.search(r'--alias\s+([^\s`]+)', text)
        if not model or not port or not Path(model).is_file():
            continue
        if any(Path(p.model) == Path(model) for p in profiles):
            continue
        key = alias[1] if alias else Path(model).stem
        profiles.append(Profile(key, friendly(key), model, int(port[1]), str(script)))
    if models.is_dir():
        for path in sorted(models.rglob('*.gguf')):
            if re.search(r'lora|mmproj|projector|-(?!00001)\d{5}-of-', path.name, re.I):
                continue
            if any(Path(p.model) == path for p in profiles):
                continue
            profiles.append(Profile(path.stem, friendly(path.name), str(path), 0))
    return profiles


def processes():
    result = []
    # Enumerating every Windows process can block on unrelated protected processes.
    # Ask Windows for the narrow name match, then inspect only those PIDs.
    query = subprocess.run(['powershell.exe', '-NoProfile', '-Command',
        '(Get-Process -Name llama-server -ErrorAction SilentlyContinue).Id | ConvertTo-Json -Compress'],
        capture_output=True, text=True, timeout=6, creationflags=subprocess.CREATE_NO_WINDOW)
    pids = json.loads(query.stdout.strip() or '[]')
    if isinstance(pids, int):
        pids = [pids]
    for process_id in pids:
        try:
            proc = psutil.Process(process_id)
            if proc.name().lower() != 'llama-server.exe':
                continue
            args = proc.cmdline() or []
            model = option(args, '--model', option(args, '-m'))
            if not model:
                continue
            result.append(dict(pid=proc.pid, created=proc.create_time(),
                               model=model, key=option(args, '--alias', Path(model).stem),
                               port=int(option(args, '--port', '8080')),
                               ctx=int(option(args, '--ctx-size', '0'))))
        except (psutil.Error, ValueError, AttributeError):
            continue
    return result


def get_json(port, path):
    with HTTP.open(f'http://127.0.0.1:{port}{path}', timeout=1.2) as response:
        return json.load(response)


def summarize(slots, limit=0):
    active = [s for s in slots if s.get('is_processing')]
    slot = max(active or slots, key=lambda s: s.get('id_task', -1), default={})
    next_token = slot.get('next_token') or [{}]
    if isinstance(next_token, list):
        next_token = next_token[0] if next_token else {}
    decoded = next_token.get('n_decoded')
    incoming = slot.get('n_prompt_tokens')
    state = 'Запущена'
    if active:
        state = 'Работает' if (decoded or 0) > 0 else 'Думает'
    used = incoming + decoded if incoming is not None and decoded is not None else None
    cap = slot.get('n_ctx') or limit
    # /slots exposes prompt + decode, not exact KV occupancy after context shifts.
    return dict(state=state, incoming=incoming, outgoing=decoded, used=used,
                capacity=cap or None, task=slot.get('id_task'), slots=len(slots))


def snapshot():
    profiles = discover_profiles()
    servers = []
    for proc in processes():
        profile = next((p for p in profiles if Path(p.model) == Path(proc['model'])), None)
        if profile is None:
            profile = Profile(proc['key'], friendly(proc['key']), proc['model'], proc['port'])
            profiles.append(profile)
        item = dict(proc, name=profile.name, profile_key=profile.key, state='Загружается',
                    incoming=None, outgoing=None, used=None, capacity=proc['ctx'] or None)
        try:
            slots = get_json(proc['port'], '/slots')
            if not isinstance(slots, list):
                raise ValueError('Unexpected slots response')
            item.update(summarize(slots, proc['ctx']))
            item['error'] = ''
        except Exception as exc:
            item['error'] = str(exc)
            # Health differentiates a disabled slots endpoint from a loading server.
            try:
                health = get_json(proc['port'], '/health')
                if health.get('status') == 'ok':
                    item['state'] = 'Нет телеметрии'
            except Exception:
                pass
        item['agent_task'] = read_opencode_task(item)
        servers.append(item)
    return dict(profiles=[asdict(p) for p in profiles], servers=servers, hardware=hardware_stats())


def stop_server(info):
    """Stop only the exact llama process observed, including creation-time validation."""
    try:
        proc = psutil.Process(info['pid'])
        if proc.name().lower() != 'llama-server.exe' or abs(proc.create_time() - info['created']) > .01:
            raise RuntimeError('Процесс изменился. Обнови список и повтори.')
        proc.terminate()
        proc.wait(timeout=20)
    except psutil.NoSuchProcess:
        pass


def launch_profile(profile):
    if profile.get('script'):
        command = ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass',
                   '-File', profile['script']]
    else:
        configured_server = os.environ.get('LOCALAI_LLAMA_SERVER')
        if configured_server:
            executable = Path(configured_server)
        else:
            candidates = sorted(LOCAL.rglob('llama-server.exe'),
                key=lambda p: ('cuda' not in str(p).lower(), str(p)))
            if not candidates:
                raise RuntimeError('llama-server.exe не найден. Задай LOCALAI_LLAMA_SERVER.')
            executable = candidates[0]
        command = [str(executable), '--model', profile['model'], '--alias', profile['key'],
                   '--host', '127.0.0.1', '--port', '8080', '--ctx-size', '8192',
                   '--parallel', '1', '--threads', '6', '--fit', 'on', '--jinja']
    log = open(ROOT / 'launcher.log', 'ab', buffering=0)
    try:
        return subprocess.Popen(command, cwd=str(LOCAL), stdin=subprocess.DEVNULL,
                                stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW)
    finally:
        log.close()


def switch_model(profile, expected_servers):
    current = processes()
    expected = {(p['pid'], p['created']) for p in expected_servers}
    if any((p['pid'], p['created']) not in expected for p in current):
        raise RuntimeError('Список процессов изменился. Повтори выбор модели.')
    for proc in current:
        stop_server(proc)
    # Confirm all previous server processes have exited before allocating new RAM.
    if processes():
        raise RuntimeError('Не удалось выгрузить текущую модель.')
    return launch_profile(profile)


if __name__ == '__main__':
    print(json.dumps(snapshot(), ensure_ascii=False, indent=2))
