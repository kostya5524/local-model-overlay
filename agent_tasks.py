"""Read-only OpenCode task timing. Select metadata only, never message content."""
import json
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import urlparse


def read_jsonc(path):
    text = path.read_text(encoding='utf-8-sig')
    text = re.sub(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*[\s\S]*?\*/',
                  lambda m: m[0] if m[0].startswith('"') else '', text)
    text = re.sub(r'("(?:\\.|[^"\\])*")|,(?=\s*[}\]])', lambda m: m[1] or '', text)
    return json.loads(text)


def read_opencode_task(server, db_path=None, config_path=None):
    db_path = Path(db_path or os.environ.get('LOCALAI_OPENCODE_DB',
                    str(Path.home()/'.local/share/opencode/opencode.db')))
    config_path = Path(config_path or os.environ.get('LOCALAI_OPENCODE_CONFIG',
                    str(Path.home()/'.config/opencode/opencode.jsonc')))
    if not db_path.is_file():
        return None
    ports = {}
    try:
        config = read_jsonc(config_path)
        for name, provider in config.get('provider', {}).items():
            url = urlparse(provider.get('options', {}).get('baseURL', ''))
            if url.hostname in ('127.0.0.1', 'localhost', '::1'):
                ports[name] = url.port or (443 if url.scheme == 'https' else 80)
    except (OSError, ValueError, AttributeError):
        pass
    try:
        with closing(sqlite3.connect(db_path.resolve().as_uri()+'?mode=ro', uri=True, timeout=.25)) as db:
            db.execute('PRAGMA query_only=ON')
            rows = db.execute('''SELECT id,model,time_busy,time_idle
                FROM session_v2 WHERE parent_id IS NULL AND time_busy IS NOT NULL
                AND time_archived IS NULL ORDER BY time_busy DESC LIMIT 100''').fetchall()
        matches = []
        for identity, model, busy, idle in rows:
            try:
                model = json.loads(model or '{}')
            except (TypeError, ValueError):
                continue
            provider = model.get('providerID')
            model_id = model.get('id') or model.get('modelID')
            if provider in ports:
                if ports[provider] != server['port']:
                    continue
            elif model_id != server['key']:
                continue
            if not isinstance(busy, (int, float)) or busy <= 0:
                continue
            end = idle if isinstance(idle, (int, float)) and idle >= busy else None
            matches.append(dict(source='OpenCode', identity=f'{identity}:{busy}',
                                started_at=busy/1000, finished_at=end/1000 if end else None,
                                running=end is None))
        active = [task for task in matches if task['running']]
        if len(active) > 1:
            return None
        if not active and server.get('state') in ('Работает', 'Думает'):
            return None
        return (active or matches or [None])[0]
    except (sqlite3.Error, OSError):
        return None
