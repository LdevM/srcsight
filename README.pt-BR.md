<div align="center">

# srcsight

**Veja sua base de código como um grafo, e descubra o que pode quebrá-la.**

O que cada arquivo pode quebrar, código morto, rotas de API que ninguém chama, dependências esquecidas<br>
e portas expostas, numa página interativa gerada com um único comando.

[![CI](https://github.com/LdevM/srcsight/actions/workflows/ci.yml/badge.svg)](https://github.com/LdevM/srcsight/actions/workflows/ci.yml)
[![Licença: MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-blue.svg)](https://github.com/LdevM/srcsight/blob/main/LICENSE)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Linguagens](https://img.shields.io/badge/l%C3%AA-Python%20%C2%B7%20JavaScript%20%C2%B7%20TypeScript-success)

[English](https://github.com/LdevM/srcsight/blob/main/README.md) · [Começo rápido](#começo-rápido) · [O que ele verifica](#o-que-o-srcsight-verifica) · [Como contribuir](https://github.com/LdevM/srcsight/blob/main/CONTRIBUTING.md)

<img src="https://raw.githubusercontent.com/LdevM/srcsight/main/docs/images/overview.png" alt="srcsight mostrando um pequeno projeto FastAPI + React como um grafo de arquivos agrupados por pasta, com os achados listados na barra lateral" width="100%">

</div>

## Por quê

Bases de código crescem por acúmulo. Depois de um tempo ninguém sabe quais arquivos ainda são usados,
até onde uma mudança no `config.py` vai respingar, ou por que a API ainda tem um endpoint de uma tela
apagada há dois anos. Linters olham um arquivo por vez; **o srcsight olha como os arquivos se encaixam**:

- **Raio de impacto**: clique num arquivo e veja todos os que dependem dele, direta ou indiretamente. Saiba o que vai quebrar antes de mexer.
- **Referências quebradas e ciclos de import**: imports de arquivos que não existem mais, arquivos que se importam em círculo.
- **Código morto**: arquivos que ninguém importa, funções e exports que ninguém usa, pastas inteiras alcançáveis só a partir de outros arquivos mortos.
- **APIs não usadas**: rotas do backend que nenhum cliente do repositório chama, dependências nunca importadas, variáveis de ambiente que ninguém lê.
- **Portas expostas**: bancos de dados publicados em todas as interfaces de rede, portas de debugger, dois serviços disputando a mesma porta, um `EXPOSE` no Dockerfile que não bate com a porta em que o código escuta.

Cada achado explica **por que importa** e o quanto o srcsight tem certeza dele (análise estática não enxerga tudo: veja [Confiança](#confiança-e-limites)).

## Recursos

- 🕸️ **Grafo interativo** dos seus arquivos, agrupados por pasta: zoom, busca, cores por área, linguagem ou raio de impacto, esconder testes.
- 💥 **Raio de impacto** de cada arquivo: quem importa direto, quem depende dele a dois ou três passos de distância.
- 🔍 **12 regras** em referências, código morto, APIs e portas ([lista completa](#o-que-o-srcsight-verifica)).
- 🧭 **Abas de rotas e portas**: cada rota de API (chamada ou não) e cada porta declarada em Compose, Dockerfiles, Kubernetes e no código.
- 📄 **Um único arquivo HTML autocontido**: funciona offline, sem servidor, fácil de anexar num PR.
- 🤖 **Pronto para CI**: `srcsight report --fail-on high` quebra o build em imports quebrados ou conflitos de porta. Saída em Markdown para comentários de PR e JSON para scripts.
- ⚙️ **Configuração do projeto** em `srcsight.toml` ou `pyproject.toml`: pontos de entrada extras, exclusões, limites, achados ignorados (os relatórios sempre listam o que foi ignorado).
- 🔒 **Somente leitura e local**: o srcsight lê arquivos, nunca executa seu código, nunca envia nada para lugar nenhum. Os valores das variáveis de ambiente nunca entram no relatório, só os nomes.

## Começo rápido

```bash
pipx install srcsight          # ou: pip install srcsight

srcsight demo                  # abre o grafo de um projeto de exemplo com problemas plantados
```

Depois aponte para o seu projeto:

```bash
srcsight html caminho/do/projeto --open    # a página interativa
srcsight report caminho/do/projeto         # os achados no terminal
srcsight impact src/core/auth.py           # o que uma mudança neste arquivo pode afetar
```

<img src="https://raw.githubusercontent.com/LdevM/srcsight/main/docs/images/blast-radius.png" alt="srcsight com config.py selecionado: os arquivos que dependem dele aparecem em laranja e o painel lateral diz que uma mudança pode afetar 5 arquivos" width="100%">

## Uso

### `srcsight html [CAMINHO]`

Gera `srcsight.html` (mude com `-o`). `--open` abre no navegador.
Na página: clique num arquivo para ver o raio de impacto (laranja = depende dele, azul = ele importa),
clique num achado para destacar os arquivos envolvidos, `/` para buscar, `Esc` para limpar.

### `srcsight report [CAMINHO]`

```
$ srcsight report
srcsight · shop
21 files · 21 imports between them · 7 API routes · 9 ports
2 high · 4 medium · 18 low · 2 info

HIGH
  Imports of files that don't exist (1)  broken-import
    • `backend/app/routes/orders.py` imports `..services.shipping`, which doesn't exist
  Host ports published twice (1)  port-conflict
    • Host port 3000 is published by 2 services: admin, web
...
```

| Opção | |
|---|---|
| `-f, --format text\|markdown\|json` | Markdown fica bom como comentário de PR; JSON inclui a varredura inteira |
| `-v, --verbose` | explica cada achado, mostra sugestões e ids |
| `--fail-on high\|medium\|low\|info` | sai com código 1 se houver achado com essa gravidade ou pior |
| `-o ARQUIVO` | grava num arquivo |
| `--exclude GLOB` | ignora arquivos (repetível); o `.gitignore` já é respeitado |
| `--ignore REGRA` | esconde uma regra (repetível) |
| `--config ARQUIVO` | usa outro arquivo de configuração |

### `srcsight impact ARQUIVO`

```
$ srcsight impact backend/app/config.py -C caminho/do/projeto
Changing backend/app/config.py can affect 5 of 20 other files (25%).

Import it directly (2):
  backend/app/db.py
  backend/app/main.py

2 steps away (3):
  backend/app/legacy_reports.py
  backend/app/routes/orders.py
  backend/app/routes/users.py
```

### Outros comandos

- `srcsight init`: cria um `srcsight.toml` comentado.
- `srcsight rules`: lista as regras.
- `srcsight demo`: o projeto de exemplo (FastAPI + React + Docker Compose) com 26 problemas plantados.

### No CI (GitHub Actions)

```yaml
- run: pipx install srcsight
- run: srcsight report --fail-on high
```

Para comentar os achados no pull request, use `srcsight report -f markdown -o srcsight.md` e uma action de comentário.

## O que o srcsight verifica

| Regra | Gravidade | O que encontra |
|---|---|---|
| **Referências** | | |
| `broken-import` | high | Import de um arquivo do projeto que não existe (movido, renomeado, apagado). Baixa quando o arquivo está fora do build pelo `tsconfig.json`. |
| `circular-import` | medium | Arquivos que se importam em ciclo. Imports só de tipos e imports dentro de funções não contam. |
| `high-blast-radius` | info | Os arquivos de que a maior parte do projeto depende, direta ou indiretamente: onde mudanças pedem cuidado extra. |
| **Código morto** | | |
| `orphan-file` | low | Arquivo que ninguém importa e que não é ponto de entrada, ou que só é importado por outros arquivos mortos. |
| `unused-export` | low | Função, classe, constante ou export nunca usado em outro lugar (nem no próprio arquivo). |
| **APIs** | | |
| `uncalled-route` | low | Rota do backend que nenhum cliente do repositório chama (fetch, axios, requests, links...). Só roda quando o repositório tem código cliente. |
| `unused-dependency` | low | Dependência de runtime em `requirements.txt`, `pyproject.toml` ou `package.json` que nada importa. |
| `unused-env-var` | low | Variável em `.env.example`, `ENV` de Dockerfile ou `environment` do Compose que o código nunca lê. |
| **Portas** | | |
| `port-conflict` | high | Dois serviços do Compose publicando a mesma porta do host: o segundo não sobe. |
| `exposed-data-port` | medium | Banco, cache ou broker publicado em todas as interfaces de rede em vez de `127.0.0.1`. |
| `exposed-debug-port` | medium | Porta de debugger publicada (inspector do Node, debugpy, JDWP, Delve, Xdebug). |
| `port-mismatch` | medium | `EXPOSE` do Dockerfile ou mapeamento do Compose que não bate com a porta em que o código escuta. |

### O que ele lê

| | |
|---|---|
| **Python** | imports (relativos, absolutos, layout `src/`, `try/except ImportError`, `if TYPE_CHECKING`), rotas Flask / FastAPI / Django, chamadas `requests` / `httpx`, `os.getenv` / `os.environ` / pydantic-settings, argumentos `port=` |
| **JavaScript / TypeScript** | ES modules, CommonJS, `import()` dinâmico, `import type`, `paths` e `baseUrl` do `tsconfig.json` / `jsconfig.json`, rotas estilo Express e Next.js, chamadas `fetch` / axios, `process.env` / `import.meta.env` / `Deno.env`, `.listen(porta)` |
| **Infraestrutura** | Docker Compose, Dockerfiles, manifests do Kubernetes, arquivos `.env` (só os nomes), schemas do Prisma |
| **Pontos de entrada** | testes, `if __name__ == "__main__"`, `[project.scripts]`, main/bin/exports/scripts do `package.json`, `<script src>` no HTML, `pages/` e `app/` do Next.js, módulos do Django, arquivos de configuração, manifests de extensões de navegador, arquivos citados em strings (`"app.main:app"`, `path.join(__dirname, "preload.js")`) |

## Confiança e limites

Análise estática lê o código; não executa. Por isso cada achado tem uma **confiança**:

- **high**: o código não deixa dúvida (uma porta publicada, import de um arquivo que não existe).
- **medium**: muito provável, mas algo que o srcsight não enxerga pode desmentir (uma função chamada via `getattr`, uma rota chamada por um app mobile que vive em outro repositório).
- **low**: o projeto usa imports dinâmicos, ou é uma biblioteca publicada cuja API é usada de fora: trate como pistas, não veredictos.

Motivos comuns de falso positivo, e a solução:

- Arquivo carregado pelo nome (plugins, `importlib`, uma convenção de framework que o srcsight não conhece): coloque em `entry` no `srcsight.toml`.
- Rota chamada de fora do repositório (app mobile, webhook, parceiro): ignore com um `[[ignore]]` e escreva o motivo.
- Pacote usado sem import (ferramenta de linha de comando, driver de banco citado numa URL): ignore do mesmo jeito.

Achou um falso positivo que o srcsight deveria entender sozinho? [Abra uma issue](https://github.com/LdevM/srcsight/issues): é assim que as regras melhoram.

## Configuração (`srcsight.toml`)

`srcsight init` cria este arquivo com todas as opções comentadas. Ele também pode ficar em `[tool.srcsight]` no `pyproject.toml`.

```toml
exclude = ["legacy/**"]              # ignorar estes arquivos (o .gitignore já é respeitado)
entry = ["plugins/*.py"]             # arquivos que rodam sem ser importados
fail_on = "high"                     # padrão para `srcsight report`

[thresholds]
blast_radius_min_files = 10          # high-blast-radius: pelo menos esta quantidade de dependentes...
blast_radius_min_share = 0.2         # ...e esta fração do projeto
blast_radius_max_findings = 5        # mostrar só os N maiores

[[ignore]]
rule = "uncalled-route"
files = ["backend/app/routes/webhooks.py"]
reason = "Chamada pela Stripe, não pelo nosso frontend"

[[ignore]]
ids = ["3f2a9c1b"]                   # um achado exato; os ids aparecem em `srcsight report -v`
reason = "Mantido de propósito"
```

## Privacidade

O srcsight roda inteiro na sua máquina. Ele lê arquivos de código e configuração, nunca os executa,
nunca acessa a rede e nunca lê os valores das variáveis de ambiente (só os nomes).
A página HTML não faz requisições externas: a biblioteca do grafo vem embutida no arquivo.

## Roadmap

- Mais linguagens: Go, Java/Kotlin, PHP, Ruby (com tree-sitter, cada uma é uma contribuição isolada).
- Ligar no grafo as chamadas do frontend às rotas do backend (ver qual tela chama qual endpoint).
- `srcsight diff`: o que uma branch mudou no grafo, e o raio de impacto de um pull request.
- Workspaces de monorepo (npm/pnpm/yarn workspaces, uv workspaces).
- Supressões no próprio código (`# srcsight: ignore[regra]`).
- Um servidor MCP para assistentes de IA perguntarem "o que essa mudança afeta?".

## Como contribuir

Contribuições em **português ou inglês** são bem-vindas. Veja o [CONTRIBUTING.md](https://github.com/LdevM/srcsight/blob/main/CONTRIBUTING.md)
para o setup, como adicionar uma regra ou uma linguagem, e o que esperar de uma revisão.
Um projeto irmão, o [dbsight](https://github.com/LdevM/dbsight), faz o mesmo para schemas de banco de dados.

Este projeto é construído com a ajuda de IA (Claude). Cada mudança é revisada, testada e validada em bases de código reais.

## Licença

[MIT](https://github.com/LdevM/srcsight/blob/main/LICENSE)
