# Notas Metodológicas e Formulação Matemática (PO)

## 1. Formulação do Problema no Contexto do SUS

O planejamento da rede de alta complexidade do Sistema Único de Saúde (SUS) é, por natureza, um problema de **expansão de rede (*Brownfield Facility Location*)** sob restrições de capacidade, orçamento público finito e assimetria regional de oferta.

Diferente de exercícios acadêmicos *Greenfield* (onde se desenha a rede do zero), o gestor estadual parte de uma base instalada $E_j \ge 0$ (equipamentos já existentes e ativos no CNES) e decide onde alocar um orçamento de $P$ novos equipamentos, decidindo simultaneamente:

1. **Onde instalar novos equipamentos** ($y_j \in \{0, \dots, U_j\}$), respeitando elegibilidade de infraestrutura ($j \in J$);
2. **Como alocar a demanda municipal** ($x_{ij} \in [0, 1]$) aos polos existentes e novos, respeitando a capacidade anual efetiva $C$ de cada aparelho.

---

## 2. Tratamento de Viés de Demanda Reprimida

Um erro metodológico comum ao otimizar serviços de saúde usando apenas a produção histórica do SIA-SUS (`PA_QTDAPR`) é **perpetuar desertos assistenciais**: municípios muito distantes de qualquer tomógrafo realizam menos exames justamente pela barreira de acesso, o que faz sua demanda realizada parecer baixa.

Para mitigar esse viés, o projeto implementa três regimes de demanda selecionáveis:

1. **Demanda Populacional (Equidade Pura):**
   $$w_i^{\text{pop}} = \text{Pop}_i \times \bar{r}_{\text{UF}}, \quad \text{onde } \bar{r}_{\text{UF}} = \frac{\sum_k \text{Exames}_k}{\sum_k \text{Pop}_k}$$
2. **Demanda Híbrida (Padrão Recomendado):**
   $$w_i^{\text{hib}} = \max\!\left(\text{Exames}_i,\; 0{,}70 \cdot w_i^{\text{pop}}\right)$$
   Preserva polos com alta demanda real observada (ex.: perfil epidemiológico/envelhecimento) e garante um piso mínimo realista para desertos assistenciais.
3. **Demanda Realizada (SIA-SUS):**
   $$w_i^{\text{real}} = \max(\text{Exames}_i, 1)$$

---

## 3. Modelos de Programação Linear Inteira Mista (MILP)

### 3.1. p-Mediana Capacitada Brownfield (*Eficiência Logística*)

$$\min \sum_{i \in I} \sum_{j \in S} w_i \, d_{ij} \, x_{ij} + M \sum_{i \in I} w_i \, u_i$$

sujeito a:

$$\sum_{j \in S} x_{ij} + u_i = 1, \quad \forall i \in I$$

$$\sum_{i \in I} w_i \, x_{ij} \le C \cdot (E_j + y_j), \quad \forall j \in S$$

$$\sum_{j \in J} y_j \le P$$

$$x_{ij} \in [0, 1], \quad u_i \in [0, 1], \quad y_j \in \{0, 1, \dots, U_j\}$$

- A variável contínua $u_i \in [0, 1]$ atua como **salvaguarda de factibilidade** com penalidade $M = 50 \cdot \max(d_{ij})$: garante que, mesmo se o usuário simular capacidades propositalmente abaixo da demanda total do estado, o solver sempre retorne uma solução ótima válida maximizando a demanda atendida e reportando transparentemente o déficit residual.
- No modo **não-capacitado**, aplicamos poda exata por dominância (*Brownfield dominance pruning*): um município $i$ nunca será realocado para um novo candidato $j$ se $d_{ij} \ge \min_{k: E_k > 0} d_{ik}$. Isso elimina >85% das variáveis de alocação preservando 100% da otimalidade global.

### 3.2. MCLP Capacitado Brownfield (*Equidade / Cobertura Máxima*)

Definindo a vizinhança de cobertura $N_i = \{j \in S : d_{ij} \le R_{\max}\}$:

$$\max \sum_{i \in I} \sum_{j \in N_i} w_i \left(1 - \varepsilon \frac{d_{ij}}{R_{\max} + 1}\right) x_{ij}$$

sujeito às restrições de cobertura ($\sum_{j \in N_i} x_{ij} \le 1$), capacidade ($\sum_{i : j \in N_i} w_i x_{ij} \le C(E_j + y_j)$) e orçamento ($\sum_{j \in J} y_j \le P$). O termo $\varepsilon = 10^{-3}$ desempata soluções de mesma cobertura priorizando o polo mais próximo.

### 3.3. Modelo Híbrido (*Trade-off Equidade + Eficiência*)

Transforma o custo de deslocamento penalizando linearmente todo quilômetro (ou minuto) que exceda o raio alvo $R_{\max}$:

$$d_{ij}^{\text{eff}} = d_{ij} + \lambda \cdot \beta \cdot \max(0,\; d_{ij} - R_{\max}), \quad \lambda \in [0, 1], \; \beta = 3{,}0$$

---

## 4. Reuso de Engenharia para Próximos Projetos da Série

As tabelas da camada Silver/Gold geradas por este pipeline (`ibge_municipios_RS`, `cnes_eq_RS`, `cnes_st_RS`, `sia_pa_od_RS`, `osrm_matrix_RS` e `gold_fluxos_reais_RS_tomografo`) já entregam a fundação direta para:
- **Ciência de Redes (Migração de Pacientes):** grafo direcionado `origem_ibge_6 → destino_ibge_6` já reconciliado com distâncias OSRM e malha IBGE.
- **Auditoria Automatizada de AIHs:** mesmo padrão de ingestão PySUS → Parquet → DuckDB, adicionando apenas `SIH-RD` e `SIGTAP`.
