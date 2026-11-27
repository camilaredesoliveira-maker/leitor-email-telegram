# Leitor de E-mails Descartáveis no Telegram
> Trabalho final de Automação e Programabilidade em Redes (UniSenac Pelotas).

Automação em Python que vigia a caixa de entrada do Gmail e, quando chega um e-mail que eu considero inútil (propaganda, newsletter, promoção) me avisa no
Telegram que posso excluí-lo.

# 1. Sobre o Projeto e Problema Resolvido
**A dor:** meu armazenamento do e-mail vive cheio e por conta da correria do dia a dia eu nunca consigo me organizar sobre o que excluir.
Lojas como a Nike, assinaturas como o Gran Cursos mandam propaganda toda hora e a caixa de entrada vira bagunça.

**A solução:** o script analisa cada e-mail novo com regras que eu mesma dei (remetentes, palavras-chave no assunto e detecção automática de newsletter). Se o e-mail é descartável, chega um aviso no Telegram dizendo de quem é, o assunto e o motivo da classificação.

**Ganho prático:** deixo de abrir e conferir e-mail por e-mail, só recebo o aviso do que realmente é lixo. E a lista de remetentes protegidos garante que e-mails importantes (faculdade, banco, trabalho) nunca sejam marcados.

# 2. Arquitetura e Fluxo de Funcionamento
```mermaid
flowchart LR
    A[⏰ Gatilho<br/>a cada 5 min] --> B[📥 Gmail via IMAP<br/>só cabeçalhos]
    B --> C{⚙️ Regras regras.yml<br/>protegido? remetente?<br/>palavra-chave? newsletter?}
    C -- descartável --> D[📲 Telegram Bot API<br/>mensagem formatada]
    C -- normal --> E[(vistos.json<br/>memória)]
    D --> E
```

**Gatilho -> Processamento -> Saída**
1. **Gatilho:** agendamento periódico (biblioteca `schedule`); também dá para rodar com `--uma vez`.
2. **Processamento:** conecta por IMAP em modo somente leitura, baixa apenas os cabeçalhos
    (`From`, `Subject`, `Message-ID`, `List-Unsubscribe`),
    converte em dicionário e aplica as regras na ordem:
    protegidos -> remetentes inúteis -> palavras-chave -> newsletter.

3. **Saída:** mensagem HTTML no Telegram. O ID do e-mail é salvo em `vistos.json` para nunca avisar duas vezes.

# 3. Tecnologias e APIs utilizadas
| Item | Uso |
|---|---|
| Python 3.9+ | linguagem do projeto |
| `imaplib` (biblioteca padrão) | protocolo **IMAP** sobre SSL para ler o Gmail |
| `requests` | chamadas HTTPS à **API do Telegram Bot** |
| `PyYAML` | leitura do arquivo de regras (`regras.yml`) |
| `python-dotenv` | credenciais por variáveis de ambiente (`.env`) |
| `schedule` | gatilho temporal |
| `email` / `logging` / `json` | decodificação de cabeçalhos, logs e memória |

# 4. Pré-requisitos e Como Executar

Pré-requisitos: Python 3.9+, conta Gmail com verificação em duas etapas e **senha de app**, e um bot do Telegram criado com o `@BotFather`.

```bash
git clone https://github.com/SEU_USUARIO/leitor-email-telegram.git
cd leitor-email-telegram

python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env              # Windows: copy .env.example .env
# edite o .env com seus dados e ajuste o regras.yml

python passo1_telegram.py         # testa o bot e descobre o chat_id
python passo2_gmail.py            # testa a conexão com o Gmail
python leitor_email.py --uma-vez # um ciclo (demo)
python leitor_email.py           # modo contínuo
```

Testes automáticos da lógica: `python -m unittest test_regras -v`

### Segurança
Nenhuma credencial fica no código: tudo vem do `.env` (ignorado pelo Git). O script abre o
Gmail em **somente leitura**, usa **senha de app** (não a senha da conta) e evita registrar
no log mensagens de erro que contenham o token do bot.

# 5. Demonstração (Resultados)

> - `docs/telegram-aviso.png` — aviso recebido no Telegram
> - `docs/log-execucao.png` — terminal mostrando o ciclo rodando

Exemplo da mensagem recebida:

```
🗑️ Pode excluir este e-mail?

De: Nike <news@nike.com>
Assunto: Promoção de 50% só hoje
Motivo: remetente na lista de descartáveis (nike.com)
```

# 6. Melhorias Futuras (Roadmap)
1. **Botões no Telegram** "🗑️ Excluir / ✅ Manter": o clique apaga o e-mail via IMAP (com confirmação).
2. **Resumo diário:** enviar um resumo diário do espaço que poderia ser liberado.