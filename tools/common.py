#!/usr/bin/env python3
"""flowme tools 共用库。

只依赖 Python 标准库。校验规则实现设计稿 v2 第 5.3 节：
  1. name 唯一且非空
  2. soul 必须是仓库内相对路径，禁止 ../、绝对路径、符号链接逃逸
  3. purpose 必须是一行、非空、适合 CLI 参数
  4. modelSuggestion 只允许字符串；缺失时不生成任何模型参数
  5. manifest 中出现禁止字段直接失败
  6. 全仓库密钥扫描；明显密钥模式立即失败，疑似内容提示 owner 人工确认

manifest 的结构校验按 schema/manifest-v1.schema.json 解释执行（内置一个
最小 schema 解释器，避免引入第三方依赖；机器上装有 jsonschema 时优先用它）。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

# --------------------------------------------------------------------------
# 常量
# --------------------------------------------------------------------------

# 设计稿 5.2：manifest 禁止字段。
BANNED_FIELDS = ("agent", "id", "folder", "groups", "skills", "memory", "secrets")

# 设计稿 5.2/13：禁止入库的凭证形态（供报告与扫描提示使用）。
BANNED_SECRET_HINTS = ("token", "bearer", "api key", "private key")

ORCA_CLI = os.environ.get("ORCA_CLI_COMMAND", "orca")


class ValidationError(Exception):
    """manifest 校验失败。"""


# --------------------------------------------------------------------------
# 仓库定位
# --------------------------------------------------------------------------

def repo_root() -> Path:
    """tools/ 的上一级即仓库根。"""
    return Path(__file__).resolve().parent.parent


# --------------------------------------------------------------------------
# 最小 JSON Schema 解释器（draft-07 子集，仅本仓库 schema 使用的关键字）
# --------------------------------------------------------------------------

def _schema_error(path, message):
    return ValidationError(f"manifest {path}: {message}")


def _check_type(value, expected, path):
    types = {
        "object": dict,
        "array": list,
        "string": str,
        "integer": int,
        "boolean": bool,
    }
    if expected == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            raise _schema_error(path, f"应为 integer，实际是 {type(value).__name__}")
        return
    cls = types.get(expected)
    if cls is None:
        raise _schema_error(path, f"schema 使用了不支持的 type: {expected!r}")
    if expected == "string" and isinstance(value, bool):
        raise _schema_error(path, "应为 string，实际是 bool")
    if not isinstance(value, cls):
        raise _schema_error(path, f"应为 {expected}，实际是 {type(value).__name__}")


def _validate_schema(value, schema, path="$"):
    if "const" in schema and value != schema["const"]:
        raise _schema_error(path, f"必须为常量 {schema['const']!r}，实际是 {value!r}")
    if "enum" in schema and value not in schema["enum"]:
        raise _schema_error(path, f"必须在 {schema['enum']!r} 中，实际是 {value!r}")
    if "type" in schema:
        _check_type(value, schema["type"], path)
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            raise _schema_error(path, f"长度 {len(value)} 小于 minLength {schema['minLength']}")
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            raise _schema_error(path, f"不匹配 pattern {schema['pattern']!r}：{value!r}")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                raise _schema_error(path, f"缺少必填字段 {key!r}")
        if schema.get("additionalProperties") is False:
            for key in value:
                if key not in props:
                    raise _schema_error(
                        path,
                        f"出现 schema 未定义的字段 {key!r}"
                        + ("（禁止字段）" if key in BANNED_FIELDS else ""),
                    )
        for key in value:
            if key in props:
                _validate_schema(value[key], props[key], f"{path}.{key}")
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            raise _schema_error(path, f"元素数 {len(value)} 小于 minItems {schema['minItems']}")
        if "items" in schema:
            for i, item in enumerate(value):
                _validate_schema(item, schema["items"], f"{path}[{i}]")


def _validate_with_jsonschema(manifest, schema):
    """机器上装有 jsonschema 时优先用它做严格校验。"""
    try:
        import jsonschema  # type: ignore
    except ImportError:
        return False
    try:
        jsonschema.validate(manifest, schema)
    except jsonschema.ValidationError as e:
        raise ValidationError(f"manifest 校验失败：{e.message} (at {list(e.absolute_path)})") from e
    return True


# --------------------------------------------------------------------------
# manifest 读取与校验（设计稿 5.3）
# --------------------------------------------------------------------------

def load_manifest(root: Path, validate: bool = True) -> dict:
    path = root / "manifest.json"
    if not path.is_file():
        raise ValidationError(f"manifest 不存在：{path}")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValidationError(f"manifest.json 不是合法 JSON：{e}") from e
    if validate:
        validate_manifest(manifest, root)
    return manifest


def _load_schema(root: Path) -> dict:
    path = root / "schema" / "manifest-v1.schema.json"
    if not path.is_file():
        raise ValidationError(f"schema 不存在：{path}")
    return json.loads(path.read_text(encoding="utf-8"))


def validate_manifest(manifest: dict, root: Path) -> None:
    schema = _load_schema(root)

    # 结构校验：优先 jsonschema（若安装），否则内置解释器。
    if not _validate_with_jsonschema(manifest, schema):
        _validate_schema(manifest, schema)

    # 设计稿 5.3.5：禁止字段直接失败（schema 已挡未知字段，这里给出明确报错）。
    for section, obj in (("$", manifest), *[(f"$.bots[{i}]", b) for i, b in enumerate(manifest.get("bots", []))]):
        for field in BANNED_FIELDS:
            if isinstance(obj, dict) and field in obj:
                raise _schema_error(section, f"禁止字段 {field!r}")

    # 设计稿 5.3.1：name 唯一且非空。
    names = [b.get("name", "") for b in manifest["bots"]]
    seen = set()
    for name in names:
        if not name:
            raise _schema_error("$.bots", "存在空的 bot name")
        if name in seen:
            raise _schema_error("$.bots", f"bot name 重复：{name!r}")
        seen.add(name)

    for i, bot in enumerate(manifest["bots"]):
        where = f"$.bots[{i}] ({bot.get('name', '?')})"

        # 设计稿 5.3.3：purpose 一行、非空、适合 CLI 参数。
        purpose = bot["purpose"]
        if "\n" in purpose or "\r" in purpose:
            raise _schema_error(where, "purpose 必须是单行")
        if purpose != purpose.strip():
            raise _schema_error(where, "purpose 首尾含空白")

        # 设计稿 5.3.4：modelSuggestion 只允许字符串（缺失不生成参数）。
        if "modelSuggestion" in bot and not isinstance(bot["modelSuggestion"], str):
            raise _schema_error(where, "modelSuggestion 只允许字符串")

        # 设计稿 5.3.2：soul 路径安全。
        _validate_soul_path(bot["soul"], root, where)


def _validate_soul_path(soul: str, root: Path, where: str) -> None:
    if os.path.isabs(soul) or soul.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", soul):
        raise _schema_error(where, f"soul 禁止绝对路径：{soul!r}")
    parts = soul.split("/")
    if any(p == ".." for p in parts):
        raise _schema_error(where, f"soul 禁止 ../：{soul!r}")
    target = root / soul
    # 符号链接逃逸：逐级检查，任何一环是符号链接都拒绝。
    current = root.resolve()
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise _schema_error(where, f"soul 路径含符号链接：{current}")
    resolved = target.resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError:
        raise _schema_error(where, f"soul 解析后逃逸出仓库：{soul!r}") from None
    if not resolved.is_file():
        raise _schema_error(where, f"soul 指向的文件不存在：{soul!r}")


# --------------------------------------------------------------------------
# 密钥扫描（设计稿 5.3.6）
# --------------------------------------------------------------------------

# 明显密钥模式：命中即 FAIL。
SECRET_DEFINITE_PATTERNS = [
    ("private key block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("github token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("gitlab personal access token", re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}\b")),
    ("slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("aws access key id", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("openai/anthropic key", re.compile(r"\bsk-(?:ant|proj)-[A-Za-z0-9_-]{20,}\b")),
    ("google api key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}\b")),
    # review 修复轮 5：HTTP 头形态的凭证。header 形态是实际使用方式，入 definite；
    # 裸 `Bearer <token>` 形态留 suspicious（见下）。模式写成 \s* 等转义序列，
    # 不会匹配本文件自身的规则文本。
    ("authorization basic header", re.compile(r"(?i)authorization\s*:\s*basic\s+[A-Za-z0-9+/=]{8,}")),
    ("authorization bearer header", re.compile(r"(?i)authorization\s*:\s*bearer\s+[A-Za-z0-9._+/=-]{16,}")),
]

# 疑似模式：提示 owner 人工确认（WARN），不直接失败。
SECRET_SUSPICIOUS_PATTERNS = [
    ("credential-like assignment",
     re.compile(r"(?i)\b(api[_-]?key|apikey|secret|token|password|passwd|pwd|private[_-]?key)\b\s*[:=]\s*[\"'][^\"']{12,}[\"']")),
    ("bearer credential", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._+/=-]{24,}")),
    ("long base64/hex constant assigned to key-like name",
     re.compile(r"(?i)\b(key|secret|token|password)[a-z_]*\s*=\s*[\"'][A-Fa-f0-9+/=]{32,}[\"']")),
]

_TEXT_SUFFIXES = {".md", ".json", ".py", ".txt", ".html", ".htm", ".yml", ".yaml",
                  ".toml", ".cfg", ".ini", ".sh", ".gitignore", ""}


def scan_secrets(root: Path) -> tuple[list[str], list[str]]:
    """扫描仓库全部文本文件。返回 (definite, suspicious)，元素为 'path:line: 描述'。"""
    definite, suspicious = [], []
    for path in sorted(_iter_repo_files(root)):
        rel = path.relative_to(root).as_posix()
        if path.suffix.lower() not in _TEXT_SUFFIXES and path.suffix:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for label, pat in SECRET_DEFINITE_PATTERNS:
                if pat.search(line):
                    definite.append(f"{rel}:{lineno}: {label}")
            for label, pat in SECRET_SUSPICIOUS_PATTERNS:
                if pat.search(line):
                    suspicious.append(f"{rel}:{lineno}: {label}")
    return definite, suspicious


def _iter_repo_files(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for fn in filenames:
            yield Path(dirpath) / fn


# --------------------------------------------------------------------------
# 现役 Orca 侧读取（只读，绝不写 ~/.orca/bots/）
# --------------------------------------------------------------------------

def orca_command() -> str:
    return ORCA_CLI


def live_bots() -> list[dict]:
    """`orca bot list --json` → 现役 bot 列表（name、id 等）。失败时报错退出。

    对输出形状做显式校验（review 修复轮 9）：顶层须为 {result: {bots: [...]}}
    或直接是列表；每个 bot 须有非空字符串 name 与 id。
    """
    cmd = [orca_command(), "bot", "list", "--json"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    except FileNotFoundError:
        sys.exit(f"无法运行 {orca_command()!r}：命令不存在")
    except subprocess.CalledProcessError as e:
        sys.exit(f"`{' '.join(cmd)}` 失败：{e.stderr.strip() or e.stdout.strip()}")
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        sys.exit(f"`{' '.join(cmd)}` 输出不是合法 JSON：{e}\n前 200 字符：{proc.stdout[:200]!r}")
    if isinstance(data, dict):
        result = data.get("result", data)
        if isinstance(result, dict):
            bots = result.get("bots")
        else:
            bots = result
    else:
        bots = data
    if not isinstance(bots, list):
        sys.exit(f"`{' '.join(cmd)}` 输出形状异常：预期 result.bots 为列表，"
                 f"实际顶层是 {type(data).__name__}、bots 是 {type(bots).__name__}")
    for i, bot in enumerate(bots):
        if not isinstance(bot, dict) \
                or not isinstance(bot.get("name"), str) or not bot.get("name") \
                or not isinstance(bot.get("id"), str) or not bot.get("id"):
            sys.exit(f"`{' '.join(cmd)}` 输出形状异常：bots[{i}] 缺少非空字符串 "
                     f"name/id：{bot!r}")
    return bots


def bots_home() -> Path:
    return Path.home() / ".orca" / "bots"


def bot_dirs_by_id() -> tuple[dict[str, Path], list[str]]:
    """扫描 ~/.orca/bots/*/bot.json，按 bot id 建索引。返回 (id→目录, 跳过原因列表)。

    设计稿 6.2.2/13：只用 bot id 匹配现役目录，不按目录名猜。
    review 修复轮 2：两个目录含同一 bot id 时不静默覆盖——剔除该 id 并警告，
    由调用方作为「现役目录未找到」处理。
    """
    index: dict[str, Path] = {}
    dirs_for_id: dict[str, list[Path]] = {}
    skipped = []
    home = bots_home()
    if not home.is_dir():
        return index, [f"目录不存在：{home}"]
    for entry in sorted(home.iterdir()):
        if not entry.is_dir():
            continue
        bot_json = entry / "bot.json"
        if not bot_json.is_file():
            skipped.append(f"{entry.name}/：无 bot.json（群组或非 bot 目录），跳过")
            continue
        try:
            meta = json.loads(bot_json.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            skipped.append(f"{entry.name}/：bot.json 无法读取（{e}），跳过")
            continue
        bot_id = meta.get("id")
        if not bot_id:
            skipped.append(f"{entry.name}/：bot.json 无 id，跳过")
            continue
        dirs_for_id.setdefault(bot_id, []).append(entry)
    for bot_id, entries in dirs_for_id.items():
        if len(entries) > 1:
            names = "、".join(e.name + "/" for e in entries)
            msg = f"id {bot_id} 同时出现在 {names}（二义，全部剔除，不静默取其中一个）"
            print(f"[warn] {msg}", file=sys.stderr)
            skipped.append(msg)
            continue
        index[bot_id] = entries[0]
    return index, skipped


# --------------------------------------------------------------------------
# SOUL / purpose 处理
# --------------------------------------------------------------------------

def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# 设计稿 6.2.5：purpose 从 SOUL.md 生成（owner 未另行提供时）。
_PURPOSE_PREFIX = re.compile(r"^你是[^，。]{1,30}（[^）]{1,30}），")


def derive_purpose(soul_text: str, bot_name: str) -> str:
    """取 SOUL.md 正文第一句，去掉「你是 X（角色），」前缀，作为一句话 purpose。"""
    lines = soul_text.splitlines()
    # 跳过标题行与空行。
    body = []
    for line in lines:
        if line.startswith("#"):
            continue
        if not line.strip():
            if body:
                break
            continue
        body.append(line)
        if len(body) >= 1:
            break
    if not body:
        raise ValidationError(f"{bot_name}: SOUL.md 没有可生成 purpose 的正文")
    first = body[0]
    match = first.find("。")
    sentence = first if match == -1 else first[: match]
    sentence = _PURPOSE_PREFIX.sub("", sentence.strip())
    if not sentence:
        raise ValidationError(f"{bot_name}: 无法从 SOUL.md 生成非空 purpose")
    if len(sentence) > 200:
        sentence = sentence[:200].rstrip()
    if not sentence:
        raise ValidationError(f"{bot_name}: purpose 为空")
    return sentence


def is_purpose_one_line(purpose: str) -> bool:
    return bool(purpose) and "\n" not in purpose and "\r" not in purpose and purpose == purpose.strip()


def needs_quote(value: str) -> bool:
    """供打印命令行使用：含空白或 shell 元字符时加单引号。"""
    return not re.fullmatch(r"[A-Za-z0-9_@%+=:,./-]+", value)


def shell_join(args: list[str]) -> str:
    return " ".join("'" + a.replace("'", "'\\''") + "'" if needs_quote(a) else a for a in args)


def slug(name: str) -> str:
    """bot 名 → 仓库目录名：小写，非安全字符转 '-'（export 与 verify 共用，
    保证 name ↔ bots/<slug>/SOUL.md 的推导一致）。"""
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", name.strip().lower())
    return s.strip("-") or "bot"
