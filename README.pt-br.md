# Laboratório de Chaos Engineering

[![CI](https://img.shields.io/badge/CI-ruff%20%C2%B7%20pytest%20%C2%B7%20kubeconform-2563eb)](.github/workflows/ci.yml)
[![Chaos](https://img.shields.io/badge/Chaos%20Mesh-experimentos%20noturnos-DB2777?logo=kubernetes&logoColor=white)](.github/workflows/chaos-experiments.yml)
[![SLOs](https://img.shields.io/badge/SLO-relat%C3%B3rios%20de%20impacto-16A34A)](docs/sample-report.md)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

[![English Version](https://img.shields.io/badge/🇺🇸_Read_in_English-E8D5B7?style=for-the-badge&logoColor=594A3C)](README.md)

Quebrar coisas de propósito e provar que a plataforma se recupera. Este laboratório injeta falhas reais — **morte de pods, latência de rede, perda de pacotes, esgotamento de CPU e memória, queda de um nó inteiro** — em um pequeno sistema Kubernetes e julga o resultado contra **SLOs medidos do ponto de vista do usuário**. Os experimentos rodam via **CI/CD** e cada execução termina com um **relatório de impacto**.

## O que este projeto demonstra

| Ideia | Onde encontrar | Por que importa |
|---|---|---|
| **Experimentos Chaos Mesh** | [`chaos/manifests/`](chaos/manifests) | PodChaos, NetworkChaos (delay, loss), StressChaos (CPU, memória), Schedule |
| **Falha de nó** | [`scripts/node-failure.sh`](scripts/node-failure.sh) | `docker stop` em um worker do kind, com tolerâncias de despejo de 30s nos pods |
| **Uma hipótese por experimento** | [`experiments/`](experiments) | cada arquivo diz o que deve acontecer, por quanto tempo e quais SLOs decidem |
| **SLOs como código** | [`slo/slos.yaml`](slo/slos.yaml) | disponibilidade, latência p95, fidelidade total; PromQL medido no gerador de carga |
| **Executor de experimentos** | [`runner/chaosctl`](runner/chaosctl) | checagem de estado estável, aborto por raio de explosão, limpeza garantida, veredictos |
| **Padrões de resiliência testados** | [`app/shop`](app/shop) | timeout, retry com backoff + jitter, circuit breaker, fallback |
| **Redes de segurança do Kubernetes** | [`k8s/`](k8s) | réplicas, topology spread, PDB, probes, limites de recursos |
| **Chaos no CI/CD** | [`chaos-experiments.yml`](.github/workflows/chaos-experiments.yml) | toda noite, sob demanda ou com o label `run-chaos` em um PR |
| **Relatórios de impacto** | [`docs/sample-report.md`](docs/sample-report.md) | veredicto, burn rate e uso do error budget por experimento |

## Arquitetura

![Diagrama de arquitetura](docs/images/architecture-diagram.svg)

```
Gerador de carga → Gateway (×3) → Inventory (×3)
                        ↑                ↑
              Prometheus coleta    Chaos Mesh injeta falhas
                        ↓
                  chaosctl julga os SLOs
```

## Como um experimento funciona

![Ciclo de vida do experimento](docs/images/experiment-lifecycle.svg)

1. **Proteção** — o chaos só roda em namespaces com o label `chaos-lab/allowed=true`.
2. **Estado estável** — os SLOs precisam estar saudáveis *antes* de quebrar qualquer coisa. Se não estiverem, o resultado é **inconclusivo** e nenhuma falha é injetada (não se aprende quebrando algo que já está quebrado).
3. **Injetar** — aplica o manifesto do Chaos Mesh (ou roda o script de falha de nó). Se a taxa de erro passar do teto do experimento, a execução **aborta** e remove a falha mais cedo.
4. **Recuperar** — a falha é removida em um bloco `finally`, então a limpeza acontece mesmo se o executor travar.
5. **Julgar** — a janela de chaos e a segunda metade da janela de recuperação são comparadas com os SLOs. Veredictos: `passed`, `failed`, `aborted`, `inconclusive`.

SLOs de gate decidem o veredicto; os informativos (por exemplo `full-fidelity`, que conta respostas degradadas do fallback) aparecem no relatório mas não reprovam a execução.

### Os experimentos

| Experimento | Falha | Hipótese |
|---|---|---|
| `pod-kill-inventory` | um pod do inventory morto a cada 20s | reagendamento + retries escondem as lacunas |
| `pod-kill-gateway` | metade dos pods do gateway mortos de uma vez | três réplicas atrás de um Service absorvem |
| `network-latency-inventory` | +300ms (±50ms) no inventory | dependência lenta fica dentro do timeout de 0,5s |
| `packet-loss-inventory` | 30% de perda de pacotes para o inventory | retries com backoff absorvem a perda |
| `cpu-stress-inventory` | CPU consumida dentro dos pods do inventory | timeout + fallback mantêm os SLOs do usuário |
| `memory-stress-inventory` | 128MB alocados nos pods do inventory | sem OOM kill dentro do limite do pod |
| `node-failure` | um nó worker parado | réplicas espalhadas + despejo em 30s mantêm os SLOs dentro do orçamento |

São **hipóteses**. Algumas podem muito bem ser rejeitadas no seu cluster — esse é o objetivo, e o relatório mostra quais e por quanto.

## Relatórios de impacto nos SLOs

![Impacto nos SLOs](docs/images/slo-impact.svg)

![Saída do chaosctl](docs/images/chaosctl-output.svg)

> As duas imagens acima são ilustrações. Os números vêm de **dados de exemplo (fixture)** (veja [`docs/sample-report.md`](docs/sample-report.md), gerado por `runner/tests/sample_report.py`), não de uma execução real em cluster. Relatórios reais são gerados pelo `chaosctl run` e publicados como artefato do workflow.

Cada relatório mostra, por SLO: o valor nas janelas estável, de chaos e de recuperação, o **burn rate** (1× = os erros chegam exatamente na velocidade que o objetivo tolera) e a fatia do **error budget** de 30 dias consumida pelo experimento.

## Estrutura do repositório

```
chaos-engineering-lab/
├── app/                     # gateway, inventory, gerador de carga (FastAPI) + testes + Dockerfile
├── runner/                  # chaosctl: o executor de experimentos (Python) + testes
├── experiments/             # um YAML por experimento: hipótese, fases, SLOs
├── slo/slos.yaml            # definições de SLO (PromQL)
├── chaos/
│   ├── manifests/           # recursos Chaos Mesh usados pelos experimentos
│   ├── schedules/           # opcional: chaos recorrente em segundo plano
│   └── workflows/           # opcional: Workflow do Chaos Mesh (latência e depois perda)
├── k8s/                     # namespace, apps, Prometheus (kustomize)
├── kind/kind-config.yaml    # 1 control-plane + 3 workers
├── scripts/                 # kind-up, install-chaos-mesh, node-failure, run-experiments
├── reports/                 # relatórios gerados (ignorados pelo git)
├── .github/workflows/       # ci.yml, chaos-experiments.yml
└── docs/                    # imagens + relatório de exemplo
```

## Tecnologias utilizadas

- **Chaos Mesh** em **Kubernetes** (kind para local e CI)
- **Prometheus** (PromQL) para SLIs e SLOs
- **Python 3.12 / FastAPI / httpx** para o sistema alvo, **Python** para o `chaosctl`
- **GitHub Actions** para CI e chaos agendado
- **Helm** (para instalar o Chaos Mesh), **kustomize**, **Docker**

## Como começar

Requer `docker`, `kind`, `kubectl`, `helm` e Python 3.11+.

```bash
# 1. Cluster + sistema alvo (constrói e carrega a imagem)
./scripts/kind-up.sh

# 2. Chaos Mesh, limitado a namespaces com a anotação chaos-mesh.org/inject=enabled
./scripts/install-chaos-mesh.sh

# 3. Instale o executor e confira se experimentos, SLOs e manifestos estão coerentes
pip install -e runner
chaosctl validate
chaosctl list

# 4. Ensaie e execute (deixe o gerador de carga aquecer por um minuto antes)
chaosctl run pod-kill-gateway --dry-run
./scripts/run-experiments.sh                    # todos os experimentos, duração completa
./scripts/run-experiments.sh --duration-scale 0.25   # teste rápido
```

Os relatórios ficam em `reports/` (um Markdown + JSON por experimento, mais `summary.md`).
Para desmontar: `kind delete cluster --name chaos-lab`.

> ⚠️ O Chaos Mesh é poderoso. Use apenas em clusters que são seus. A proteção por label, o teto de aborto e o filtro de namespace existem para que um erro de digitação não afete nada fora de `chaos-lab`.

## Rodando no CI/CD

O [`chaos-experiments.yml`](.github/workflows/chaos-experiments.yml) cria um cluster kind, faz o deploy do sistema, instala o Chaos Mesh, roda os experimentos e publica o resumo na página da execução e os relatórios como artefato. Ele roda:

- **toda noite** (05:00 UTC),
- **manualmente** pela aba *Actions* (escolha um experimento ou `all`, e opcionalmente encurte as fases),
- em um **pull request** com o label `run-chaos`.

O `--fail-on-breach` faz o job falhar quando alguma hipótese é rejeitada, então uma regressão de resiliência fica tão visível quanto um teste unitário quebrado.

## Testes e qualidade de código

```bash
cd app    && pip install -r requirements-dev.txt && ruff check . && pytest
cd runner && pip install -e ".[dev]"             && ruff check . && pytest
chaosctl validate          # a partir da raiz do repositório
```

O que os testes cobrem: a lógica de resiliência da aplicação (retries, breaker, fallback) e todo o `chaosctl` contra um **Prometheus, kubectl e relógio falsos** — incluindo recusa por estado estável, aborto por raio de explosão, limpeza após injeção que falha e a matemática dos SLOs.

**O que eles não cobrem:** o Chaos Mesh, o kind e o Prometheus reais. Esse caminho ponta a ponta é exercitado pelo workflow *Chaos experiments*, então rode-o antes de confiar nos números no seu cluster.

## Configuração

| Variável | Usada por | Descrição |
|---|---|---|
| `INVENTORY_URL` | gateway | endereço do serviço inventory |
| `INVENTORY_TIMEOUT_SECONDS`, `INVENTORY_RETRIES`, `INVENTORY_BACKOFF_SECONDS` | gateway | política de timeout e retry |
| `BREAKER_FAILURE_THRESHOLD`, `BREAKER_RESET_SECONDS` | gateway | circuit breaker |
| `TARGET_URL`, `LOADGEN_RPS` | gerador de carga | o que chamar e com que velocidade |
| `PROMETHEUS_URL` | chaosctl | alternativa ao `--prom-url` |

Veja [`app/.env.example`](app/.env.example). Não há credenciais neste repositório.

## Contribuindo

1. Faça um fork e crie uma branch a partir de `main`.
2. Rode as verificações acima e o `chaosctl validate`.
3. Para um novo experimento: adicione o manifesto, um `experiments/*.yaml` com hipótese clara e SLOs de gate, e abra um PR com o label `run-chaos`.
4. Mudanças em `chaos/`, `experiments/`, `slo/` e `runner/` exigem revisão de um responsável ([`CODEOWNERS`](.github/CODEOWNERS)).

Veja o [CHANGELOG.md](CHANGELOG.md) para o histórico de versões.

## Licença

Distribuído sob a [Licença MIT](LICENSE).
