"""Testes automáticos da lógica de decisão. Rode: python -m unittest -v"""
import unittest
from email.header import Header

from leitor_email import avaliar_email, extrair_dados, normalizar

REGRAS = {
    "remetentes_protegidos": ["faculdade.edu.br"],
    "remetentes_inuteis": ["nike.com"],
    "palavras_chave_assunto": ["promocao", "desconto"],
    "detectar_newsletter": True,
}


class TesteAvaliacao(unittest.TestCase):
    def test_normalizar_remove_acento_e_caixa(self):
        self.assertEqual(normalizar("PROMOÇÃO"), "promocao")

    def test_remetente_inutil(self):
        ok, motivo = avaliar_email("news@nike.com", "Olá", False, REGRAS)
        self.assertTrue(ok)
        self.assertIn("nike.com", motivo)

    def test_palavra_chave_com_acento(self):
        ok, _ = avaliar_email("a@loja.com", "Super Promoção hoje", False, REGRAS)
        self.assertTrue(ok)

    def test_newsletter_por_unsubscribe(self):
        ok, _ = avaliar_email("a@loja.com", "Novidades", True, REGRAS)
        self.assertTrue(ok)

    def test_protegido_ganha_de_tudo(self):
        ok, _ = avaliar_email("prof@faculdade.edu.br", "Promoção de notas", True, REGRAS)
        self.assertFalse(ok)

    def test_email_normal_nao_e_marcado(self):
        ok, motivo = avaliar_email("amigo@gmail.com", "Almoço amanhã?", False, REGRAS)
        self.assertFalse(ok)
        self.assertIsNone(motivo)


class TesteExtracao(unittest.TestCase):
    def test_cabecalho_com_acento_e_unsubscribe(self):
        assunto = Header("Promoção de 50%", "utf-8").encode()
        cabecalho = (
            f"From: Nike <news@nike.com>\r\nSubject: {assunto}\r\n"
            "Message-ID: <abc@x>\r\nList-Unsubscribe: <mailto:u@x>\r\n\r\n"
        ).encode()
        dados = extrair_dados(cabecalho, "7")
        self.assertEqual(dados["assunto"], "Promoção de 50%")
        self.assertEqual(dados["remetente_email"], "news@nike.com")
        self.assertTrue(dados["tem_unsubscribe"])
        self.assertEqual(dados["id"], "<abc@x>")


if __name__ == "__main__":
    unittest.main()
