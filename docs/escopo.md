# srcsight: escopo decidido (2026-12-11)

Irmão do [dbsight](https://github.com/LdevM/dbsight): um comando, uma página HTML
interativa com o grafo do código, achados com explicação e nível de confiança, modo CI.

## O que analisa
1. **Referências entre arquivos (coração do projeto)**: grafo de dependências,
   raio de impacto ("mexer em X afeta N arquivos"), ciclos, arquivos centrais demais.
2. **Código morto**: arquivos órfãos, exports não usados, com nível de confiança
   (frameworks e imports dinâmicos geram falsos positivos).
3. **APIs não usadas**, as três leituras:
   - A. rotas do backend que nenhum cliente do repo chama;
   - B. funções/classes públicas sem uso;
   - C. integrações esquecidas (dependência instalada sem uso, env var de API não lida).
4. **Portas, só análise estática**: portas declaradas em compose, Dockerfile, k8s, .env
   e código, e os conflitos entre elas. Nada de escanear rede.

## Decisões técnicas
- Python, mesma base do dbsight (render HTML, achados, config, `--fail-on`).
- tree-sitter como parser; MVP com Python + JavaScript/TypeScript.
- 100% local e somente leitura.
- Open source, licença MIT. Nome livre no PyPI, npm e GitHub (verificado em 2026-12-11).

## Status (2026-12-12)

MVP (0.1.0) implementado: as 12 regras das 4 áreas, página interativa, `report` / `impact` / `demo` / `init` / `rules`,
config `srcsight.toml`. Validado em projetos reais (dbsight, apps Next.js, Vite, Electron) para reduzir falsos positivos.
Detalhes técnicos em `CLAUDE.md`; para usuários, `README.md` / `README.pt-BR.md`.
