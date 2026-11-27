# ML Cupom Bot

Aplicação local em Python + Playwright que busca cupons disponíveis do **Mercado Livre** em múltiplas fontes, ativa os cupons oficiais na sua conta e testa automaticamente no seu carrinho para aplicar o **maior desconto**.

## Funcionalidades

- **Sessão persistente e segura**: abre uma janela visível do Chromium com perfil local (`.browser-profile`). Você faz login normalmente na sua conta (incluindo 2FA/CAPTCHA, se o site pedir), sem salvar senhas em texto puro.
- **Página oficial do Mercado Livre** (`mercadolivre.com.br/cupons`): percorre a vitrine de cupons, ativa os cupons disponíveis na conta e coleta códigos visíveis.
- **Agregadores públicos**: busca cupons em paralelo (Cuponomia, Méliuz, Cuponation, Promobit, Pelando) com tratamento resiliente caso algum site esteja indisponível.
- **Importação manual**: aceita códigos via `--codes` ou arquivos `.txt`, `.csv` e `.json` (como `cupons.txt`).
- **Otimização automática no carrinho**: testa cada cupom no carrinho (`--mode best`), mede a economia real em `R$` e deixa aplicado o cupom com o maior desconto.

## Instalação

```bash
cd ml-cupom-bot
python3 -m venv .venv
source .venv/bin/activate   # No Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
```

## Como usar

### 1. Fluxo completo (buscar em todas as fontes + ativar oficiais + aplicar o melhor no carrinho)

```bash
python main.py run
```

Opções úteis:
- `--mode first`: para assim que o primeiro cupom válido for aplicado.
- `--codes MELI10,DESCONTO15`: inclui códigos extras na execução.
- `--file meus_cupons.csv`: carrega códigos de um arquivo `.txt`, `.csv` ou `.json`.
- `--no-official` / `--no-aggregators`: desativa alguma fonte específica.
- `--delay 2.5`: ajusta o intervalo (em segundos) entre tentativas no carrinho.
- `--export resultados.json`: salva um relatório JSON com todos os cupons testados.

### 2. Apenas coletar e listar cupons (sem alterar o carrinho)

```bash
python main.py collect --output cupons_encontrados.json
```

### 3. Testar apenas códigos manuais direto no carrinho

```bash
python main.py apply --codes MELI10,DESCONTO20
```

## Testes

```bash
pytest
```
