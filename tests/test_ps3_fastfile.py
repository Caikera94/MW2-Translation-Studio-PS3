# -*- coding: utf-8 -*-
"""Testes do motor dos FastFiles do MW2 de PS3 (ps3_fastfile.py) e da adaptação PC -> PS3.

Rodar:  python -m unittest discover -s tests -v
Os testes com arquivos reais usam a pasta 'Arquivos fastfile ps3 mw2' ao lado do projeto (ou a variável
PS3_FF_DIR) e são pulados se ela não existir."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import ps3_fastfile as P  # noqa: E402

FF_DIR = os.environ.get("PS3_FF_DIR") or os.path.join(os.path.dirname(ROOT), "Arquivos fastfile ps3 mw2")


def _ff(name):
    path = os.path.join(FF_DIR, name + ".ff")
    if not os.path.isfile(path):
        raise unittest.SkipTest(f"{path} não encontrado")
    with open(path, "rb") as f:
        return f.read()


def _strings(ff_bytes):
    return {s["key"]: s["text"] for s in P.Zone(P.decompress_ff_bytes(ff_bytes)[1]).read_strings()}


class TestHelpers(unittest.TestCase):
    def test_alias_roundtrip(self):
        for off in (0, 1, 0x12345, 0x0FFFFFFE):
            v = P.make_alias(off)
            self.assertTrue(P.is_alias(v))
            self.assertEqual(P.alias_offset(v), off)
        self.assertEqual(P.make_alias(0x1665A8), 0x401665A9)   # bloco 4, 28 bits (IW4)

    def test_subset_exact(self):
        idx, got = P._subset_exact([5, 7, 11, 3], 10)
        self.assertEqual(got, 10)
        self.assertEqual(sum([5, 7, 11, 3][i] for i in idx), 10)

    def test_str_escape(self):
        txt = 'Linha 1\nDiga "oi" \\ fim'
        self.assertEqual(P.str_value_to_game_text(P.escape_str_value(txt)), txt)

    def test_block_roundtrip(self):
        data = bytes(range(256)) * 256
        self.assertEqual(P.inflate_block(P.deflate_block(data)), data)

    def test_incompressible_block_is_stored(self):
        data = os.urandom(P.BLOCK)
        blk = P.deflate_block(data)
        self.assertEqual(blk[0], 0)              # tamanho 0x0000 = bloco guardado sem compressão
        self.assertEqual(P.inflate_block(blk), data)


class TestAdaptation(unittest.TestCase):
    def setUp(self):
        try:
            from studio_common import adapt_pt_for_ps3
        except Exception as e:  # tkinter ausente etc.
            raise unittest.SkipTest(str(e))
        self.adapt = adapt_pt_for_ps3

    def test_param_becomes_glyph(self):
        new, _ = self.adapt("Press \x01 to select.", "Aperte ^3&&1^7 para selecionar.")
        self.assertEqual(new, "Aperte \x01 para selecionar.")

    def test_pc_key_becomes_ps3_button(self):
        new, _ = self.adapt("Hold ^3[{+attack}]^7 to swing your right icepick.",
                            "Segure ^3Right Mouse^7 para golpear com sua piqueta de gelo direita.",
                            "Hold ^3Right Mouse^7 to swing your right icepick.")
        self.assertEqual(new, "Segure ^3[{+attack}]^7 para golpear com sua piqueta de gelo direita.")

    def test_color_only_difference_is_ignored(self):
        new, _ = self.adapt("Press and hold &&1 to defuse.", "Segure^3 &&1 ^7para desarmar.",
                            "Press and hold ^3&&1^7 to defuse.")
        self.assertIsNone(new)

    def test_number_instead_of_param(self):
        new, _ = self.adapt("Guest 2", "Convidado &&1")
        self.assertEqual(new, "Convidado 2")


class TestRealFiles(unittest.TestCase):
    def test_header(self):
        data = _ff("code_post_gfx")
        hdr = P.parse_ff_header(data)
        self.assertEqual(hdr.version, 0x10D)
        self.assertEqual(hdr.file_size, len(data))

    def test_no_change_is_identical(self):
        data = _ff("code_post_gfx")
        out, rep = P.patch_ff_bytes(data, {})
        self.assertEqual(P.decompress_ff_bytes(data)[1], P.decompress_ff_bytes(out)[1])

    def test_translate_code_post_gfx(self):
        data = _ff("code_post_gfx")
        tr = {"MENU_RESUMEGAME": "Continuar Jogo (texto bem mais longo que o original para ir ao espaço extra)",
              "MENU_OPTIONS": "Opções"}
        out, rep = P.patch_ff_bytes(data, tr)   # a própria função reabre e confere a zone gerada
        self.assertEqual(P.parse_ff_header(out).file_size, len(out))
        self.assertEqual(_strings(out)["MENU_OPTIONS"], "Opções")

    def test_common_subtitles_follow_translation(self):
        data = _ff("common")
        key = "VIDSUBTITLES_AF_CAVES_VIDEO11"
        pt = "^2MacTavish: ^7Temos uma UMP boa. Eles têm mil. (frase bem maior para testar o espaço extra)"
        out, rep = P.patch_ff_bytes(data, {key: pt})
        self.assertGreater(rep["table_redirected"], 0)
        # a verificação interna (verify_tables) já confere a célula; aqui só garante que a tabela continua legível
        rows = P.Zone(P.decompress_ff_bytes(out)[1]).read_video_subtitles_table()
        self.assertEqual(len(rows), 176)

    def test_key_alias_entry(self):
        z = P.Zone(P.decompress_ff_bytes(_ff("so_intel_boneyard"))[1])
        aliased = [e for e in z.entries() if e.key is None]
        self.assertTrue(aliased)                      # SENTRY_MOVE: chave por ponteiro

    def test_translate_level_keeps_size(self):
        data = _ff("so_killspree_favela")
        z = P.Zone(P.decompress_ff_bytes(data)[1])
        key = next(iter(z.entries())).key_str
        out, rep = P.patch_ff_bytes(data, {key: "Texto de teste"})
        self.assertLess(abs(len(out) - len(data)), 4096)

    def test_group_after_ff_byte(self):
        """O byte 0xFF que fecha o recurso anterior não faz parte do primeiro texto (travava o jogo)."""
        data = _ff("so_download_arcadia")
        z = P.Zone(P.decompress_ff_bytes(data)[1])
        first = z.runs[0][0]
        self.assertEqual(first.text, b'"Exodus"')
        out, _rep = P.patch_ff_bytes(data, {first.key_str: '"Êxodo"'})
        new = P.decompress_ff_bytes(out)[1]
        self.assertEqual(new[first.pos - 1:first.pos + 8], b"\xff" * 9)
        self.assertEqual(new[first.pos + 8:first.pos + 9], b'"')

    def test_sibling_objectives_follow_translation(self):
        data = _ff("so_download_arcadia")
        out, _rep = P.patch_ff_bytes(data, {"SO_DOWNLOAD_ARCADIA_OBJ_REGULAR": "Baixe os dados.",
                                            "ARCADIA_INTROSCREEN_LINE_1": "X"})
        got = _strings(out)
        for k in ("REGULAR", "HARDENED", "VETERAN"):
            self.assertEqual(got["SO_DOWNLOAD_ARCADIA_OBJ_" + k], "Baixe os dados.")


if __name__ == "__main__":
    unittest.main()
