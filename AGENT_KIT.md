# Cara pakai paket agent ORI

## Isi

| File | Fungsi | Kapan masuk konteks |
| --- | --- | --- |
| `CLAUDE.md` | Aturan inti, alur kerja, invarian | Setiap sesi |
| `.claude/rules/*.md` | Aturan Python, test, keamanan | Hanya saat file yang cocok disentuh |
| `.claude/skills/next-task/` | Perintah `/next-task` | Saat Anda panggil |
| `.claude/agents/reviewer.md` | Review dengan konteks bersih (Sonnet) | Langkah review |
| `docs/specs/0.1.md` | Perilaku presisi rilis 0.1 | Per bagian |
| `docs/tasks/0.1.md` | 9 task berurutan | Per task |
| `docs/SDD.md` | Desain produk | Hanya bagian yang dicari |
| `docs/STATUS.md` | Serah terima antar sesi | Awal sesi |

## Langkah awal

1. Pindahkan folder ini **ke luar OneDrive**. Sinkronisasi mengunci file dan ikut menyalin `.venv`.
2. Baca `docs/specs/0.1.md`, terutama yang bertanda **(P)**. Ubah yang tidak Anda setujui sebelum coding.
3. Di folder itu: `git init`, lalu buka Claude Code.
4. Ketik `/next-task`.
5. Setelah satu task selesai, periksa hasilnya, commit, lalu `/clear` sebelum task berikutnya.

## Agar hemat token

- Satu task per sesi, `/clear` di antaranya.
- Jangan tempel SDD ke chat atau meng-`@import`-nya di `CLAUDE.md`.
- Model: Sonnet untuk task biasa. Pertimbangkan model lebih kuat untuk T4 dan T7.

## Soal "tanpa bug"

Tidak ada instruksi yang bisa menjamin itu. `CLAUDE.md` hanya arahan dan bisa terlewat. Penjaga yang lebih keras, berurutan: test dari spec, `scripts/check.py`, CI tiga OS, review terpisah, lalu review Anda sendiri.

## Opsional: hook penegak (aktifkan sendiri)

Setelah T1 selesai, hook `Stop` bisa menahan agent berhenti selama gate gagal. Saya sengaja tidak mengaktifkannya, karena hook menjalankan perintah otomatis di mesin Anda.

1. Buat `.claude/hooks/stop_check.py`:

```python
import json
import subprocess
import sys
from pathlib import Path

data = json.load(sys.stdin)
if data.get("stop_hook_active"):
    sys.exit(0)  # one retry only; avoids loops
root = Path(__file__).resolve().parents[2]
if not (root / "scripts" / "check.py").exists():
    sys.exit(0)
venv = root / ".venv"
python = next(
    (p for p in (venv / "Scripts" / "python.exe", venv / "bin" / "python") if p.exists()),
    Path(sys.executable),
)
result = subprocess.run(
    [str(python), "scripts/check.py"], cwd=root, capture_output=True, text=True
)
if result.returncode:
    print((result.stdout + result.stderr)[-3000:], file=sys.stderr)
    sys.exit(2)
```

2. Tambahkan ke `.claude/settings.json`:

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "python",
            "args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/stop_check.py"]
          }
        ]
      }
    ]
  }
}
```

Hook ini menjalankan seluruh gate setiap kali agent berhenti, termasuk setelah sekadar menjawab pertanyaan. Kalau terasa lambat, matikan.

## Rilis berikutnya

Saat 0.1 selesai, minta agent menulis `docs/specs/0.2.md` dan `docs/tasks/0.2.md` dengan format sama, review dulu, lalu perbarui baris "Current release" di `CLAUDE.md`.
