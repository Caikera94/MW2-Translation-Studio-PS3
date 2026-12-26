# -*- coding: utf-8 -*-
"""
Módulo comum do MW2 Translation Studio PS3: imports, caminhos, log de erros, dicionário e utilitários.

MW2 Translation Studio PS3 — Call of Duty: Modern Warfare 2 (2009) para PlayStation 3: porte da tradução PT-BR
já feita para o PC para os FastFiles do PS3 (All-in-One: .STR + Legendas + Builder .EXE, sem OAT) — por Caikera
"""
import os
import re
import io
import csv
import sys
import html
import json
import hashlib
import time
import random
import shutil
import zipfile
import logging
import tempfile
import traceback
import threading
import subprocess
import urllib.request
import urllib.parse
import urllib.error
import ssl
from concurrent.futures import ThreadPoolExecutor
import tkinter as tk
from tkinter import ttk, filedialog, messagebox


def get_app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


APP_DIR = get_app_dir()
try:
    os.chdir(APP_DIR)
except Exception:
    pass

CRASH_LOG_PATH = os.path.join(APP_DIR, "studio_crash_report.log")
logging.basicConfig(
    filename=CRASH_LOG_PATH,
    level=logging.ERROR,
    format="%(asctime)s [%(levelname)s] %(message)s",
    encoding="utf-8"
)


def log_unhandled_exception(exc_type, exc_value, exc_traceback):
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_traceback)
        return
    logging.error("Exceção não tratada no Studio:", exc_info=(exc_type, exc_value, exc_traceback))


sys.excepthook = log_unhandled_exception


def log_unhandled_thread_exception(args):
    """Erros não tratados em threads (lotes, extração, compilação...) também vão para o log de falhas.
    Antes eles sumiam: o sys.excepthook só vale para a thread principal."""
    if args.exc_type is SystemExit:
        return
    logging.error(
        f"Exceção não tratada na thread '{getattr(args.thread, 'name', '?')}':",
        exc_info=(args.exc_type, args.exc_value, args.exc_traceback)
    )


threading.excepthook = log_unhandled_thread_exception

try:
    from PIL import Image, ImageTk, ImageOps
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    from deep_translator import GoogleTranslator
    HAS_DEEP_TRANSLATOR = True
except ImportError:
    HAS_DEEP_TRANSLATOR = False

try:
    from mw2_dicionario import (
        PROTECTED_GLOSSARY,
        COMBO_TOKEN_RE,
        EXACT_MILITARY_UTTERANCES,
        PRE_TRANSLATION_SUBS,
        POST_REPAIR_EXACT_VALUES,
        POST_REPAIR_REGEXES,
        DEEP_KEY_OVERRIDES,
        USER_AGENTS,
        NAME_KEY_PREFIXES,
        GAME_NAME_TRANSLATIONS,
        GAME_REVIEWED_KEY_TRANSLATIONS,
    )
except ImportError as e:
    logging.error(f"Falha ao importar mw2_dicionario.py: {e}")
    raise RuntimeError(
        "O arquivo 'mw2_dicionario.py' não foi encontrado na pasta do projeto!\n"
        "Certifique-se de que 'mw2_dicionario.py' está na mesma pasta antes de executar."
    ) from e

# =============================================================================
# O JOGO DE DESTINO: CALL OF DUTY: MODERN WARFARE 2 (2009, motor IW4)
# =============================================================================
GAME_TITLE = "Call of Duty: Modern Warfare 2"
GAME_SHORT = "MW2"
GAME_YEAR = "2009"
SOURCE_GAME_SHORT = "MW2CR"           # de onde vem a tradução oficial: Modern Warfare 2 Campaign Remastered (2020)
SOURCE_GAME_TITLE = "Call of Duty: Modern Warfare 2 Campaign Remastered"
GAME_EXES = ("iw4sp.exe", "iw4mp.exe")
GAME_SP_EXE = GAME_EXES[0]
OAT_GAME_DIRNAME = "iw4"            # subpasta que o Unlinker do OAT usa para o MW2
STEAM_APP_ID = "10180"
STEAM_FOLDER_NAMES = ("Call of Duty Modern Warfare 2",)
# No MW2 de PS3 a tabela video/subtitles.csv (legendas das cinemáticas de carregamento) fica no common.ff, junto
# com as chaves VIDSUBTITLES_* do common.str: as células de texto da tabela apontam para esses mesmos textos
VIDEO_CSV_FF = "common"
# Tradução oficial do MW2CR: a pasta com os .ff de idioma (por_*.ff; eng_*.ff opcionais) e os arquivos StringEd
# que o Studio gera a partir deles para o assistente de porte
MWR_FF_DIRNAMES = ("arquivos em portugues do cod modern warfare 2 campaign remastered", "mw2cr_ff", "MW2CR",
                   "mwr_ff")
MWR_PT_FILENAME = "legendas_MW2CR_PTBR.txt"
MWR_EN_FILENAME = "legendas_MW2CR_INGLES.txt"
STATUS_FILENAME = "mw2_ps3_traducao_status.json"
BACKUP_DIRNAME = "_backup_original_mw2_ps3_ptbr"
# Versão de PS3: os .ff ficam soltos em PS3_GAME/USRDIR (disco/ISO), ou em dev_hdd0/game/<ID>/USRDIR (RPCS3/HDD)
PLATFORM_NAME = "PS3"
# BLUS30377 = EUA/Coreia (a versão destes .ff); os demais são as outras regiões do MW2 de PS3
PS3_GAME_IDS = ("BLUS30377", "BLES00683", "BLES00684", "BLES00685", "BLES00686", "BLES00687", "BLES00690",
                "BLES00691", "BLJM61006", "BLJM61007", "BCAS20096", "NPUB30636", "NPEB00675")


def is_singleplayer_ff(ff_name):
    """.FF da campanha (o que o Studio traduz). Fica de fora todo o multiplayer: os mapas (mp_*.ff, *_load.ff),
    os *_mp.ff e os textos do MP (localized_common_mp.ff, localized_code_post_gfx_mp.ff). Aceita 'nome' ou 'nome.ff'."""
    base = os.path.basename(ff_name or "").lower()
    if base.endswith(".ff"):
        base = base[:-3]
    if not base or base.startswith(("mp_", "localized_")) or base.endswith(("_mp", "_load")):
        return False
    return not re.match(r"^patch\d*$", base)


def is_video_csv_ff(ff_name):
    return (ff_name or "").lower() == VIDEO_CSV_FF


def game_zone_dir(game_path):
    """Pasta com os .ff (em inglês) do MW2 de PS3.

    No PS3 os .ff ficam soltos na USRDIR. Aceita a própria USRDIR, a pasta acima dela (PS3_GAME ou a raiz do
    disco/ISO extraída) ou uma pasta solta só com os .ff (ex.: 'Arquivos .ff do ps3'), para trabalhar sem o jogo."""
    if not game_path:
        return ""
    def _has_ff(d):
        try:
            return os.path.isdir(d) and any(fn.lower().endswith(".ff") for fn in os.listdir(d))
        except OSError:
            return False
    for sub in (
        "", "USRDIR", os.path.join("PS3_GAME", "USRDIR"),
        "zone", os.path.join("USRDIR", "zone"), os.path.join("PS3_GAME", "USRDIR", "zone"),
    ):
        cand = os.path.join(game_path, sub) if sub else game_path
        if _has_ff(cand):
            return cand
    return game_path


def game_main_dir(game_path):
    """Pasta 'main' do jogo (busca de arquivos do Unlinker). Com a pasta solta de .ff, usa a própria pasta."""
    main = os.path.join(game_path or "", "main")
    return main if os.path.isdir(main) else (game_path or "")


PAYLOAD_FILENAME = "mw2_ps3_ptbr_payload.dat"
# Vídeos traduzidos que vão no instalador e substituem os do jogo (ficam na pasta do projeto, com o mesmo nome)
VIDEO_FILES = ("legal.bik", "intro_credits_load.bik")


def bik_problem(path):
    """Motivo pelo qual o arquivo não serve como vídeo Bink do jogo ("" = está certo)."""
    try:
        with open(path, "rb") as f:
            head = f.read(8)
    except OSError as e:
        return str(e)
    if len(head) < 8 or head[:3] != b"BIK":
        return "não é um vídeo Bink (.bik)"
    if int.from_bytes(head[4:8], "little") + 8 != os.path.getsize(path):
        return "o vídeo está incompleto ou corrompido"
    return ""



INSTALLER_TEMPLATE_FILENAME = "installer_template.py"


def load_installer_template():
    """Lê o código-fonte do instalador standalone (installer_template.py) como texto.

    O arquivo é Python válido (pode ser verificado por linters); os marcadores __NOME__ são
    substituídos pelo Studio antes de gerar o instalador."""
    candidates = [
        os.path.join(getattr(sys, "_MEIPASS", ""), INSTALLER_TEMPLATE_FILENAME),
        os.path.join(APP_DIR, INSTALLER_TEMPLATE_FILENAME),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), INSTALLER_TEMPLATE_FILENAME),
    ]
    for p in candidates:
        if p and os.path.isfile(p):
            with open(p, "r", encoding="utf-8") as f:
                return f.read()
    raise FileNotFoundError(
        f"O modelo do instalador '{INSTALLER_TEMPLATE_FILENAME}' não foi encontrado na pasta do Studio."
    )


def normalize_dashes(text):
    """Converte travessões Unicode em hífen ASCII (a fonte do jogo não tem travessão)."""
    if not text:
        return text
    t = text
    t = re.sub(r'^[—–―‒−]\s*', '- ', t)
    t = re.sub(r'(?<=\\n)[—–―‒−]\s*', '- ', t)
    t = re.sub(r'(?<=\n)[—–―‒−]\s*', '- ', t)
    t = re.sub(r'(\^[0-9])\s*[—–―‒−]\s*', r'\1- ', t)
    t = re.sub(r'(?<=\S)\s*[—–―‒−]\s+(?=\S)', ' - ', t)
    t = re.sub(r'(?<=\S)\s+[—–―‒−]\s*(?=\S)', ' - ', t)
    t = re.sub(r'([A-Za-zÀ-ÿ])[—–―‒−]([A-Za-zÀ-ÿ])', r'\1 - \2', t)
    t = t.replace("—", "-").replace("–", "-").replace("―", "-").replace("‒", "-").replace("−", "-")
    return t


# =============================================================================
# LEITURA DE ARQUIVOS .STR COM VÁRIOS IDIOMAS (MW2CR / StringEd)
# =============================================================================
_STR_BLOCK_RE = re.compile(
    r'REFERENCE[ \t]+([^\r\n]+)((?:\r?\n[ \t]*LANG_[A-Z_]+[ \t]+"(?:[^"\\]|\\.)*")+)'
)
_STR_LANG_RE = re.compile(r'LANG_([A-Z_]+)[ \t]+"((?:[^"\\]|\\.)*)"')
PORTUGUESE_LANG_KEYS = ("PORTUGUESE", "BRAZILIAN_PORTUGUESE", "BRAZILIAN", "PORTUGUESE_BR", "PTBR")


def read_text_any_encoding(path):
    """Lê texto tentando UTF-8 (estrito) e depois windows-1252."""
    for enc in ("utf-8-sig", "windows-1252"):
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read()
        except UnicodeDecodeError:
            continue
    with open(path, "r", encoding="windows-1252", errors="replace") as f:
        return f.read()


def parse_multilang_str_file(path):
    """Lê um .str/.txt no formato StringEd e devolve {REFERENCE: {"ENGLISH": "...", "PORTUGUESE": "..."}}.

    Aceita blocos com um ou vários idiomas (LANG_ENGLISH, LANG_PORTUGUESE...). A primeira ocorrência vence."""
    content = read_text_any_encoding(path)
    out = {}
    for ref_raw, langs_blob in _STR_BLOCK_RE.findall(content):
        ref_id = ref_raw.strip()
        if not ref_id or ref_id in out:
            continue
        langs = {}
        for lang, text in _STR_LANG_RE.findall(langs_blob):
            langs.setdefault(lang.upper(), text)
        out[ref_id] = langs
    return out


def pick_portuguese(langs):
    """Texto em português de um bloco multi-idioma. Nunca devolve o inglês por engano."""
    for k in PORTUGUESE_LANG_KEYS:
        if langs.get(k):
            return langs[k]
    others = [v for k, v in langs.items() if k != "ENGLISH" and v]
    return others[0] if len(others) == 1 else None


def pick_english(langs):
    return langs.get("ENGLISH")


# =============================================================================
# TOKENS DO CALL OF DUTY E VALIDAÇÕES DE TEXTO
# =============================================================================
COD_TOKEN_RE = re.compile(r'\[\{[^\}]+\}\]|&&\d+|%[0-9.\-$]*[sdiuf]|\^\d')


def cod_tokens(text):
    return COD_TOKEN_RE.findall(text or "")


def token_kind(tok):
    if tok.startswith("[{"):
        return "botao"
    if tok.startswith("&&"):
        return "param"
    if tok.startswith("%"):
        return "formato"
    return "cor"


def auto_fix_tokens(en_text, pt_text):
    """Ajusta os códigos do texto em PT para os códigos do inglês do MW2 (2009).

    Quando o MW2CR usa outros códigos (ex.: outro nome de botão), troca na mesma ordem desde que a
    quantidade por tipo (botão, parâmetro, formato, cor) seja igual.
    Devolve (texto_ajustado, ok, observacao)."""
    en_toks = cod_tokens(en_text)
    pt_toks = cod_tokens(pt_text)
    if sorted(en_toks) == sorted(pt_toks):
        return pt_text, True, ""

    fixed = pt_text
    changed = []
    for kind in ("botao", "param", "formato", "cor"):
        en_k = [t for t in en_toks if token_kind(t) == kind]
        pt_k = [t for t in pt_toks if token_kind(t) == kind]
        if sorted(en_k) == sorted(pt_k) or len(en_k) != len(pt_k) or not en_k:
            continue
        # substitui cada ocorrência na ordem em que aparece no texto PT
        it = iter(en_k)
        pattern = re.compile("|".join(re.escape(t) for t in sorted(set(pt_k), key=len, reverse=True)))
        fixed = pattern.sub(lambda m: next(it, m.group(0)), fixed)
        changed.append(kind)

    ok = sorted(cod_tokens(fixed)) == sorted(en_toks)
    missing = [t for t in set(en_toks) if t not in fixed]
    if ok:
        note = "códigos ajustados para o MW2 (" + ", ".join(changed) + ")" if changed else ""
    else:
        note = "códigos divergentes" + (f": faltam {', '.join(sorted(missing))}" if missing else "")
    return fixed, ok, note


# Códigos de ícone de botão do MW2 Campaign Remastered (caracteres de controle 0x01-0x1F, ex.: 0x11 = analógico
# direito). O MW2 de 2009 não tem esses ícones: no jogo eles aparecem como caractere inválido.
CR_BUTTON_GLYPH_RE = re.compile(r'[\x01-\x08\x0b\x0c\x0e-\x1f]')


def cr_button_glyphs(text):
    return sorted(set(CR_BUTTON_GLYPH_RE.findall(text or "")))


def glyph_names(glyphs):
    return ", ".join(f"U+{ord(g):04X}" for g in glyphs)


def visible_glyphs(text):
    """Mostra os códigos de ícone do MW2CR de forma legível (ex.: '⟦U+0011⟧')."""
    return CR_BUTTON_GLYPH_RE.sub(lambda m: f"⟦U+{ord(m.group(0)):04X}⟧", text or "")


# Nomes dos ícones de botão do PS3 que aparecem nos textos em inglês do MW2 (os outros saem como U+00XX)
PS3_GLYPH_LABELS = {
    "\x01": "✕", "\x02": "◯", "\x03": "▢", "\x04": "△",
    "\x10": "analógico esq.", "\x11": "analógico dir.",
}


def glyph_labels(glyphs):
    """Ex.: '✕ (U+0001), ▢ (U+0003)'."""
    out = []
    for g in glyphs:
        name = PS3_GLYPH_LABELS.get(g)
        out.append(f"{name} (U+{ord(g):04X})" if name else f"U+{ord(g):04X}")
    return ", ".join(out)


# Nomes de tecla/mouse da versão de PC: no PS3 o texto deve usar o ícone do botão (ou [{comando}])
_PC_KEY_WORDS_RE = re.compile(
    r"(?<![A-Za-zÀ-ÿ])(?:Left Mouse|Right Mouse|Middle Mouse|Mouse\d?|mouse|Clique|clique|CLIQUE|Clicar|clicar|Teclado|teclado|"
    r"Tecla|tecla|ESC|ESCAPE|ENTER|BACKSPACE|SPACE|TAB|SHIFT|CTRL|ALT|F\d{1,2})\b")
_PC_KEY_WORDS_EN_RE = re.compile(
    r"\b(?:Mouse|mouse|Click|click|CLICK|Keyboard|keyboard|Key|key|KEY|ESC|ESCAPE|ENTER|BACKSPACE|SPACE|TAB|SHIFT|"
    r"CTRL|ALT|F\d{1,2})\b")
_PARAM_TOKEN_RE = re.compile(r"&&\d+")
_FMT_TOKEN_RE = re.compile(r"%[0-9.\-$]*[sdiuf]")
_CMD_TOKEN_RE = re.compile(r"\[\{[^}]+\}\]")


def _multiset_diff(a, b):
    """Itens de a que faltam em b, contando repetições (['x','x'] - ['x'] = ['x'])."""
    rest = list(b)
    out = []
    for t in a:
        if t in rest:
            rest.remove(t)
        else:
            out.append(t)
    return out


def tag_issues(en_text, pt_text):
    """Problemas de códigos/tags da tradução em relação ao inglês do PS3. Lista de textos curtos; vazia = OK.

    É a regra do filtro "Erros de Tags" e do aviso vermelho do editor. Os textos estão no formato do banco
    (\\n e \\" com escape)."""
    en_text = en_text or ""
    pt_text = pt_text or ""
    if not pt_text.strip():
        return []
    issues = []

    # Ícones de botão do PS3 (o "quadradinho"): mesmo ícone e mesma quantidade que o inglês
    en_g = CR_BUTTON_GLYPH_RE.findall(en_text)
    pt_g = CR_BUTTON_GLYPH_RE.findall(pt_text)
    missing_g = _multiset_diff(en_g, pt_g)
    extra_g = _multiset_diff(pt_g, en_g)
    if missing_g and extra_g:
        # botão errado no lugar do certo (ex.: ▢ onde o inglês tem △)
        issues.append(f"Ícone de botão trocado: tem {glyph_labels(extra_g)}, o inglês do PS3 usa {glyph_labels(missing_g)}")
    elif missing_g:
        issues.append(f"Ícone de botão do PS3 faltando: {glyph_labels(missing_g)}")
    elif extra_g:
        if any(g not in en_g for g in extra_g):
            issues.append(f"Ícone de botão que o inglês do PS3 não tem: {glyph_labels(extra_g)}")
        else:
            issues.append(f"Ícone de botão repetido a mais: {glyph_labels(extra_g)}")

    # &&N e %s: faltando = valor do jogo não aparece; sobrando = o jogo não tem valor para ele (pode travar)
    for rx, name in ((_PARAM_TOKEN_RE, "Parâmetro"), (_FMT_TOKEN_RE, "Formato")):
        en_t, pt_t = rx.findall(en_text), rx.findall(pt_text)
        miss = sorted(set(en_t) - set(pt_t))
        extra = sorted(set(pt_t) - set(en_t))
        if miss:
            issues.append(f"{name} ausente: {', '.join(miss)}")
        if extra:
            issues.append(f"{name} que o inglês não tem: {', '.join(extra)} (pode travar o jogo)")

    # [{comando}] do botão
    en_c, pt_c = _CMD_TOKEN_RE.findall(en_text), _CMD_TOKEN_RE.findall(pt_text)
    miss_c = sorted(set(en_c) - set(pt_c))
    extra_c = sorted(set(pt_c) - set(en_c))
    if miss_c:
        issues.append(f"Botão ausente: {', '.join(miss_c)}")
    if extra_c:
        hint = " (no PS3 o inglês usa o ícone)" if en_g else ""
        issues.append(f"Botão que o inglês não tem: {', '.join(extra_c)}{hint}")
    if pt_text.count("[{") != pt_text.count("}]"):
        issues.append("[{ e }] desbalanceados")

    # Cores ^N
    miss_col = sorted(set(re.findall(r"\^\d", en_text)) - set(re.findall(r"\^\d", pt_text)))
    if miss_col:
        issues.append(f"Cor ausente: {', '.join(miss_col)}")
    if re.search(r"\^(?![\d^])", pt_text):
        issues.append("Cor ^ malformada (sem número)")

    # Restos da versão de PC
    pc_words = [w for w in dict.fromkeys(_PC_KEY_WORDS_RE.findall(pt_text))]
    if pc_words and not _PC_KEY_WORDS_EN_RE.search(en_text):
        issues.append(f"Tecla/mouse do PC: {', '.join(pc_words)}")

    # Quebras de linha
    en_nl, pt_nl = en_text.count("\\n"), pt_text.count("\\n")
    if en_nl and not pt_nl:
        issues.append(f"Quebra de linha \\n ausente (inglês tem {en_nl})")
    elif pt_text.rstrip(" ").endswith("\\n") and not en_text.rstrip(" ").endswith("\\n"):
        issues.append("\\n sobrando no fim")

    # Barra invertida ou aspas soltas quebram o .str
    body = re.sub(r'\\[n"\\]', "", pt_text)
    if "\\" in body:
        issues.append("Barra invertida \\ solta")
    if '"' in body:
        issues.append('Aspas " sem \\ antes')

    bad_chars = cp1252_unsupported_chars(pt_text)
    if bad_chars:
        issues.append(f"Caracteres que o jogo mostra como '?': {' '.join(bad_chars)}")
    return issues


_UPPER_PROTECT_RE = re.compile(COD_TOKEN_RE.pattern + r'|\\n|\\"')


def upper_preserving_tokens(text):
    """MAIÚSCULAS sem alterar códigos do jogo ([{+activate}], ^7, &&1, %s, \\n)."""
    out, last = [], 0
    for m in _UPPER_PROTECT_RE.finditer(text or ""):
        out.append(text[last:m.start()].upper())
        out.append(m.group(0))
        last = m.end()
    out.append((text or "")[last:].upper())
    return "".join(out)


def cp1252_unsupported_chars(text):
    """Caracteres que não existem no windows-1252 (o jogo os mostraria como '?')."""
    bad = set()
    for ch in text or "":
        try:
            ch.encode("windows-1252")
        except UnicodeEncodeError:
            bad.add(ch)
    return sorted(bad)


# =============================================================================
# TEXTO DO MW2CR QUE PODE NÃO SER O DO MW2 (MESMA CHAVE, OUTRO CONTEÚDO)
# =============================================================================
# O MW2CR roda no motor do Advanced Warfare e herdou textos dele em várias chaves que também existem no MW2
# (ex.: GAME_CUSTOM_GAMEMODE = "...de Call of Duty: Advanced Warfare", MENU_INTEL = "TRAPAÇAS DE INFORMAÇÕES"),
# ou mudou o texto (MENU_SELECT_ARCADEMODE virou a descrição do modo). Sem o inglês do MW2CR não dá para comparar,
# então estes sinais marcam a linha para revisão em vez de aplicá-la direto.
OTHER_GAME_NAME_RE = re.compile(r"Advanced Warfare|Infinite Warfare|Black Ops|\bGhosts\b|Remaster", re.IGNORECASE)
_SPEAKER_PREFIX_RE = re.compile(r"^\s*(?:\^\d)?[^\^:\n]{1,40}:\s*\^\d\s*")


def _text_body(text):
    """Texto sem o nome de quem fala ("^2Gaz: ^7"), sem códigos do jogo e com espaços normalizados."""
    t = _SPEAKER_PREFIX_RE.sub("", text or "")
    t = COD_TOKEN_RE.sub("", t).replace("\\n", " ").replace("\n", " ")
    return re.sub(r"\s+", " ", t).strip()


def mwr_text_mismatch(en_text, pt_text):
    """Motivo para desconfiar que a tradução do MW2CR não corresponde ao inglês do MW2, ou None.

    O texto sempre começa com 'verifique:' (o porte usa isso para deixar a linha desmarcada)."""
    if not en_text or not pt_text:
        return None
    m = OTHER_GAME_NAME_RE.search(pt_text)
    if m and not OTHER_GAME_NAME_RE.search(en_text):
        return f"verifique: cita outro jogo ({m.group(0)})"
    a, b = len(_text_body(en_text)), len(_text_body(pt_text))
    if a and ((b > 2.0 * a and b - a > 15) or (b < 0.5 * a and a - b > 15)):
        return f"verifique: tamanho muito diferente do inglês do MW2 ({a} → {b} letras)"
    return None


# =============================================================================
# ADAPTAÇÃO DAS TRADUÇÕES DO PC PARA O PS3 (mesma REFERENCE, inglês às vezes diferente)
# =============================================================================
# No PS3 os ícones de botão são caracteres de controle dentro do texto (0x01 = X, 0x02 = Círculo, 0x03 =
# Quadrado, 0x04 = Triângulo, 0x10/0x11 = analógicos...), onde o PC usa &&1 (tecla passada pelo jogo) ou o nome
# da tecla ("^3Left Mouse^7"). Um &&1 que o PS3 não preenche pode travar o jogo; um nome de tecla do PC fica errado.
PS3_GLYPH_RE = CR_BUTTON_GLYPH_RE
_PARAM_RE = re.compile(r"&&(\d)")
_COLORED_PARAM_RE = re.compile(r"\^\d(\s*)&&(\d)(\s*)\^\d")
_TOKENISH_RE = re.compile(r"^(?:\s|\^\d|\[\{[^}]+\}\]|&&\d|[\x01-\x08\x0b\x0c\x0e-\x1f]|\d|[.,:;!?\-+/()])*$")


def _diff_middle(a, b):
    """(trecho de a, trecho de b) que sobra depois de tirar o começo e o fim em comum."""
    p = 0
    n = min(len(a), len(b))
    while p < n and a[p] == b[p]:
        p += 1
    s = 0
    while s < n - p and a[len(a) - 1 - s] == b[len(b) - 1 - s]:
        s += 1
    return a[p:len(a) - s], b[p:len(b) - s]


def adapt_pt_for_ps3(en_ps3, pt, en_pc=None):
    """Ajusta uma tradução feita para o PC ao inglês do PS3 quando a diferença é só de código de botão/parâmetro.

    Devolve (texto_novo, motivo) ou (None, None) quando não há nada seguro a fazer. Os textos usam o formato do
    banco (\\n e \\" com escape)."""
    if not pt or not en_ps3:
        return None, None
    new, why = pt, []
    en_params = _PARAM_RE.findall(en_ps3)
    glyphs = PS3_GLYPH_RE.findall(en_ps3)

    # 1. o inglês do PC e o do PS3 diferem só num trecho de código (tecla do PC -> botão do PS3, &&1 -> número...)
    #    Diferença só de cor/espaço (^3&&1^7 x &&1) não muda nada na tela: fica como está.
    if en_pc and en_pc != en_ps3:
        old_mid, new_mid = _diff_middle(en_pc, en_ps3)
        old_s = old_mid.strip()
        cosmetic = sorted(_button_tokens(old_mid)) == sorted(_button_tokens(new_mid))
        if (old_s and not cosmetic and _TOKENISH_RE.match(new_mid) and len(old_s) <= 30
                and new.count(old_s) == 1):
            if not new_mid.strip():
                new = re.sub(r"\s*" + re.escape(old_s), "", new, count=1)
            else:
                new = new.replace(old_s, new_mid.strip(), 1)
            why.append("trecho do PC '%s' -> PS3 '%s'" % (old_s, visible_glyphs(new_mid.strip())))

    pt_params = _PARAM_RE.findall(new)
    # 2. o PS3 mostra o ícone do botão direto no texto e não passa parâmetro: &&N vira o ícone
    if pt_params and not en_params and glyphs:
        def _glyph(n):
            i = int(n) - 1
            return glyphs[i] if 0 <= i < len(glyphs) else glyphs[0]
        new = _COLORED_PARAM_RE.sub(lambda m: m.group(1) + _glyph(m.group(2)) + m.group(3), new)
        new = _PARAM_RE.sub(lambda m: _glyph(m.group(1)), new)
        why.append("&&N -> ícone do botão do PS3 (%s)" % glyph_names(sorted(set(glyphs))))
    # 3. o PS3 passa o botão como parâmetro (&&1) onde a tradução tem o código de tecla [{...}]
    elif en_params and not pt_params:
        extra = [t for t in re.findall(r"\[\{[^}]+\}\]", new) if t not in en_ps3]
        if len(extra) == 1 and len(set(en_params)) == 1:
            new = new.replace(extra[0], "&&" + en_params[0], 1)
            why.append("%s -> &&%s" % (extra[0], en_params[0]))
    # 4. a tradução tem um &&N que o inglês do PS3 não tem (e não há ícone para pôr no lugar): o &&N vira o
    #    número que o inglês do PS3 traz ("Guest 1") ou sai
    pt_params = _PARAM_RE.findall(new)
    if pt_params and not en_params and not glyphs:
        nums = re.findall(r"\d+", COD_TOKEN_RE.sub("", en_ps3))
        if len(nums) == 1 and len(pt_params) == 1:
            new = _COLORED_PARAM_RE.sub(lambda m: m.group(1) + "&&" + m.group(2) + m.group(3), new)
            new = _PARAM_RE.sub(nums[0], new)
            why.append("&&N -> %s (número do inglês do PS3)" % nums[0])
        else:
            new = _COLORED_PARAM_RE.sub(lambda m: (m.group(1) or m.group(3)), new)
            new = re.sub(r"\s*&&\d", "", new)
            why.append("&&N removido (o PS3 não passa esse valor)")
    if new == pt:
        return None, None
    new = re.sub(r"(\^\d)\1+", r"\1", new)                                   # ^3^3 -> ^3
    new = re.sub(r"(&&\d|[\x01-\x08\x0b\x0c\x0e-\x1f])(?=[A-Za-zÀ-ÿ])", r"\1 ", new)  # "&&1Sentinela"
    new = re.sub(r"(?<=[A-Za-zÀ-ÿ])(&&\d|[\x01-\x08\x0b\x0c\x0e-\x1f])", r" \1", new)
    return new, "; ".join(why)


def _button_tokens(text):
    """Códigos que mudam o que aparece na tela: &&N, [{comando}] e ícones de botão (cores e espaços não contam)."""
    return re.findall(r"&&\d|\[\{[^}]+\}\]|[\x01-\x08\x0b\x0c\x0e-\x1f]", text or "")


# Linha para testar no jogo se a fonte do MW2 exibe todos os acentos do PT-BR
PTBR_GLYPH_TEST_LINE = "Ação ÇÃÕ ç ã õ â ê ô à á é í ó ú ü Á É Í Ó Ú Â Ê Ô À Ü ª º « » ¿ ¡ … ° ²"
