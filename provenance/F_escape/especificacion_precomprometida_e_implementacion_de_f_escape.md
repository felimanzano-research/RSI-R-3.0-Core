# RSI-R-3.0-Core — Especificación Precomprometida y Plan de Implementación: `F_escape`

**Fecha:** 1 de diciembre de 2026  
**Fase:** Sprint 1 (`R-2.2-F`) — Intervención correctiva post-autopsia de `F_bridge`  
**Base congelada:** `RSI_R_3_0_Core_Sprint1_F_bridge_COMPLETO.zip` (SHA-256: `b790c71a04126eb752d1b791081a2061542d1353e971b89df639f8eb4579eeb1`)  
**Referencia causal:** `RSI_R_3_0_Core_Sprint1_Autopsia_meta_search_F_escape_informe.md`  
**Estado:** Especificación precomprometida previa a la implementación. Gate 1 pendiente; Sprint 2 bloqueado; semillas piloto (`65001–65005`) y confirmatorias (`70001–70020`) intactas.

---

## 1. Propósito, Alcance e Invariantes No Negociables

La autopsia de `F_bridge` demostró que el sobrecoste en transferencia ($+22{,}42\%$ frente a `A_capped`) no se debe a ausencia de candidatos en la gramática ni a incapacidad del banco puente, sino a una **doble barrera secuencial**:

1. **`HindsightFilter`** veta el $98{,}08\%$ ($153/156$) de los eventos escaneados de cuencas alternativas (`queue=undecided`) y el $100\%$ ($48/48$) de la coadaptación exacta exclusivamente por `insufficient_resolution` (con $0/48$ diferimientos prematuros).
2. **Las compuertas locales de $w=3$ (`dev` y `val`)** rechazan el $11/12$ en `dev` y el $12/12$ en `val` de esos candidatos, impidiendo que alcancen `val_bridge` ($w=4$), donde reducen el coste $U$ en un $-38{,}83\%$ y la suma $U$ de los tres bancos en un $-25{,}64\%$ ($10/12$ sin inflación Occam).

**Objetivo de `F_escape`:** Habilitar una vía genérica, determinista y presupuestariamente cerrada para que un candidato objeto descartado por expectativas locales del incumbente pueda contrastarse sobre los tres bancos (`dev`, `val`, `val_bridge`) bajo un criterio estricto de no regresión y ahorro agregado.

### Invariantes congelados (prohibido modificar)

* **Unidad abstracta de trabajo (`F0-events-v3`):**
  $$U = 576 \cdot \text{vm\_steps} + 373 \cdot \text{obs\_ops} + 635 \cdot \text{qf\_lia\_ops}$$
* **Techos presupuestarios y reserva transaccional:** $6.500.000.000\ U$ por generación, $72.000.000.000\ U$ por campaña, reserva de cierre $\min(250.000.000,\ \lfloor L_{\text{eff}} / 10 \rfloor)$ sobre el mismo `Ledger` padre.
* **Presupuesto de búsqueda:** `meta_limit = 24`, `meta_budget = 400`, `max_evals = 8` (no se añade una novena evaluación), `mutation_depth = 1`, `slots_e1`, `pareto_u`, `use_val_bridge = True`.
* **Cero listas blancas o negras sintácticas:** Prohibido referenciar `undecided`, `prune=0`, `p_ifpos`, `p_sub` u otros operadores concretos en las reglas de filtrado, ordenación o admisión.
* **Cero fugas de *holdouts*:** Ninguna decisión consulta `solved` ni las etiquetas ocultas de `held` o `transfer`.
* **Aislamiento experimental:** `F_dom` y *Stitch* (`use_stitch = False`) permanecen desactivados. Cuando `escape_mode == 'off'`, el sistema debe conservar paridad lógica exacta bit a bit con `F_bridge`.

---

## 2. Especificación Formal Cerrada (`escape_mode = 'heuristic_v1'`)

Esta sección fija de manera definitiva las decisiones abiertas en §9.3 del informe de autopsia antes de modificar el código.

### 2.1 Recolección del *pool* de escape (sin falsificar `HindsightFilter`)

Dentro de `meta_search.py::meta_candidate_filter`:

1. Se ejecuta `HindsightFilter.evaluate_policy(cand)` **sin modificar su lógica ni su veredicto**. Si falla, `filter_decisions` registra exactamente el rechazo histórico (`reason = 'hindsight_rejected'`).
2. Un candidato entra en `escape_pool` si y solo si cumple conjuntamente las cinco condiciones:
   * Superó todas las comprobaciones estructurales previas: tipado, ejecutabilidad, permisos de ranura, no identidad con el incumbente y no equivalencia universal frente al archivo y candidatos vistos.
   * **Ámbito restringido (`object_only`):** solo modifica ranuras objeto (`queue`, `hole`, `prune`); las ranuras meta (`library`, `hindsight`, `meta_queue`) son idénticas a las del incumbente.
   * El rechazo de `HindsightFilter` tiene exactamente `reason == 'insufficient_resolution'`.
   * Cero diferimientos prematuros: `premature_ancestor_deferrals == 0`.
   * Su firma canónica (`universal_signature` o cuerpo canónico normalizado) no existe todavía en `escape_pool` (deduplicación estricta preservando el primer `discovery_index`).
3. El tamaño máximo del *pool* queda acotado de forma natural por el presupuesto de escaneo (`meta_budget = 400`), con un tope defensivo explícito `escape_pool_max_size = 512` (si se alcanzara, se detiene la inserción sin reordenar los ya recogidos).

### 2.2 Selección determinista y memoria de rotación por incumbente

El diagnóstico sobre las trazas del ZIP mostró que, sin memoria de intentos fallidos, una ordenación estática con una sola plaza por generación queda bloqueada repitiendo el candidato `#0` en todas las generaciones (por ejemplo `Q=cost, P=0`), impidiendo alcanzar cuencas situadas en las posiciones `#4–#6`.

Para resolverlo de forma completamente genérica:

1. **Estado de rotación (`escape_tried_sigs`):** El estado evolutivo mantiene una tupla ordenada y deduplicada de firmas canónicas de candidatos que ya fueron **completamente evaluados y no promovidos** por la vía `escape` contra el `incumbent.id` actual.
   * Cada vez que cambia `incumbent.id` (por cualquier promoción ordinaria, meta o de escape), `escape_tried_sigs` se reinicia a `()`.
   * Si la evaluación del candidato de escape se interrumpe por `BudgetExhausted` antes de completar los bancos requeridos, su firma **no** se añade a `escape_tried_sigs` (no se castiga un truncamiento externo).
2. **Candidatos elegibles no intentados:** Se filtra `escape_pool` reteniendo exclusivamente aquellos con `sig not in escape_tried_sigs`.
   * Si el conjunto resultante está vacío (no hubo candidatos elegibles o todos los disponibles para el incumbente actual ya fueron intentados), **no se selecciona ningún candidato de escape** y la plaza se devuelve íntegramente al plan ordinario.
3. **Clave de ordenación determinista y genérica:** Entre los elegibles no intentados, se elige el mínimo según la tupla:
   $$K(c) = \big(\text{nodes}(c),\ -\lvert \text{changed\_slots}(c, r) \rvert,\ -\text{resolved\_count}(c),\ \text{discovery\_index}(c)\big)$$
   donde:
   * $\text{nodes}(c)$ es el número de nodos AST de la política candidata (prioriza cuencas estructuralmente parsimoniosas frente a mutaciones barrocas del incumbente).
   * $-\lvert \text{changed\_slots}(c, r) \rvert$ prioriza la coadaptación multirranura (cambios coordinados en objeto) frente a perturbaciones de una sola ranura a igual tamaño AST.
   * $-\text{resolved\_count}(c)$ prioriza mayor resolución de conflictos entre empates.
   * $\text{discovery\_index}(c)$ garantiza determinismo estricto independiente de `PYTHONHASHSEED`.

### 2.3 Reserva de plaza en `evaluation_plan` (tope estricto de $8$)

* El presupuesto de evaluaciones del lote permanece fijado en `max_evals = 8`.
* Si existe un candidato seleccionado $c_{\text{esc}}$ del *pool* de escape:
  * El plan ordinario recibe como máximo `max_evals - 1` ($7$) plazas.
  * $c_{\text{esc}}$ se inserta en el plan en el índice fijo `min(1, len(ordinary_plan))` (inmediatamente después del candidato ordinario `#0`, o en el índice `0` si el plan ordinario está vacío).
  * **Justificación:** colocarlo en posición `1` protege la oportunidad del mejor candidato ordinario (`#0`) y evita a la vez que la vía de escape quede sistemáticamente decapitada en la cola (`#7`) cuando una generación se acerque al techo de $6{,}5\ \text{B } U$.
* Si no existe $c_{\text{esc}}$, el plan ordinario conserva las $8$ plazas íntegras sin coste adicional.
* Si un candidato ya entró en el plan ordinario (no debería ocurrir porque `escape_pool` contiene solo rechazados por hindsight), nunca puede aparecer duplicado en el plan.

### 2.4 Predicado de admisión de tres bancos (`escape_3bank_comparison`)

El candidato $c_{\text{esc}}$ se evalúa bajo el **mismo `Ledger` padre** con cortocircuito secuencial para no desperdiciar $U$ en candidatos inválidos:

1. **Etapa 1 — `dev` ($w=3$):** Se evalúa $c_{\text{esc}}$ en `development` y se comprueba el predicado local `escape_local_check(dev_cand, dev_ref)`:
   * Cobertura observacional no regresiva y no trivial: $C_{\text{dev}}(c) \ge C_{\text{dev}}(r)$ y $C_{\text{dev}}(c) > 0$.
   * Preservación estricta de tareas: $\text{lost\_ids}_{\text{dev}} = \emptyset$.
   * No inflación Occam en tareas comunes consistentes: $\Delta \text{DAG}_{\text{dev}} \le 0$ y $\Delta \text{nodos\_comp}_{\text{dev}} \le 0$.
   * *(No se exige mejora local de expansiones ni de $U$ en `dev`.)*
   * Si falla: motivo `escape_dev_rejected:<subreason>` y **cortocircuito** (no se evalúan `val` ni `val_bridge`).
2. **Etapa 2 — `val` ($w=3$):** Se evalúa $c_{\text{esc}}$ en `validation` y se comprueba `escape_local_check(val_cand, val_ref)` con idénticos requisitos:
   * $C_{\text{val}}(c) \ge C_{\text{val}}(r)$, $C_{\text{val}}(c) > 0$, $\text{lost\_ids}_{\text{val}} = \emptyset$, $\Delta \text{DAG}_{\text{val}} \le 0$ y $\Delta \text{nodos\_comp}_{\text{val}} \le 0$.
   * Si falla: motivo `escape_val_rejected:<subreason>` (p. ej. `escape_val_rejected:occam_gate_bloat`) y **cortocircuito** (no se evalúa `val_bridge`).
3. **Etapa 3 — `val_bridge` ($w+1=4$):** Se reutiliza la evaluación cacheada del incumbente en el puente (evaluada como máximo una vez por metabúsqueda bajo el mismo `Ledger`) y se evalúa $c_{\text{esc}}$ en `val_bridge`, exigiendo conjuntamente:
   * Cobertura observacional no inferior: $C_{\text{bridge}}(c) \ge C_{\text{bridge}}(r)$.
   * Ahorro estricto de $U$ en el puente: $U_{\text{bridge}}(c) < U_{\text{bridge}}(r)$.
   * Regla conservadora de expansiones: $E_{\text{bridge}}(c) \le E_{\text{bridge}}(r)$ (incluso si $C_{\text{bridge}}(c) > C_{\text{bridge}}(r)$).
   * Si falla: motivo `escape_bridge_rejected:<subreason>`.
4. **Etapa 4 — Ahorro agregado estricto en los tres bancos:**
   $$U_{\text{total}}(c) = U_{\text{dev}}(c) + U_{\text{val}}(c) + U_{\text{bridge}}(c) < U_{\text{dev}}(r) + U_{\text{val}}(r) + U_{\text{bridge}}(r) = U_{\text{total}}(r)$$
   * Pesos iguales ($1:1:1$) sobre los tres bancos, informando además $\Delta U_{\text{dev}}$, $\Delta U_{\text{val}}$ y $\Delta U_{\text{bridge}}$ por separado.
   * Si falla: motivo `escape_rejected:no_aggregate_u_saving`.
   * Si supera las cuatro etapas: candidato marcado `accepted = True`, `acceptance_route = 'escape'`, `reason = 'escape_accepted:bridge_and_total_u_gain'`.

*Verificación retrospectiva pre-código:* sobre los $12$ ensayos de `autopsia_contrafactual.json`, este predicado admite exactamente $10/12$ y rechaza $2/12$ (`60344/G14` y `60351/G12`) por `escape_val_rejected:occam_gate_bloat`.

### 2.5 Competencia limpia en `select_winner` y cierre transaccional

* Todos los candidatos objeto aceptados en `F_escape` —tanto los de la vía ordinaria (`pareto_u` + `val_bridge`) como el eventual candidato aceptado por la vía `escape`— disponen de observaciones completas y medidas bajo el mismo `Ledger` para los tres bancos (`dev`, `val`, `val_bridge`).
* En modo `escape_mode == 'heuristic_v1'`, `select_winner` ordena exclusivamente los candidatos objeto con `accepted == True` (completamente evaluados antes de cualquier truncamiento) minimizando la clave:
  $$R(c) = \big(-C_{\text{bridge}}(c),\ -C_{\text{val}}(c),\ U_{\text{total}}(c),\ E_{\text{val}}(c),\ \text{nodes}(c),\ \text{eval\_index}(c)\big)$$
* Se preserva intacta la alternancia histórica de precedencia objeto/meta (`select_winner` no concede prioridad artificial a la vía `escape` sobre un candidato ordinario que ahorre más $U_{\text{total}}$ o consiga mayor cobertura en el puente).
* Al activar la reserva de cierre transaccional (`reserve_commit` / `release_commit`), el comportamiento es idéntico al de `F_bridge`: si `BudgetExhausted` interrumpe una evaluación, el candidato parcial se descarta y `select_winner` actúa únicamente sobre el prefijo completado.

---

## 3. Contratos Exactos por Módulo

El diseño preserva el grafo acíclico de dependencias (DAG) de `rsi_r_2/` sin añadir nuevas aristas entre módulos cognitivos ni dependencias externas.

| Módulo | Modificación exacta y contrato de interfaz | Impacto en DAG |
| :--- | :--- | :--- |
| `rsi_r_2/tasks.py` | Añadir `escape_local_check(cand_obs, ref_obs) -> dict` (devuelve `passed`, `reason`, `lost_ids`, `delta_common_dag_gates`, `delta_common_compressed_nodes`, `cand_U`, `ref_U`) y `escape_3bank_comparison(dev_cand, dev_ref, val_cand, val_ref, bridge_cand, bridge_ref) -> dict` (valida las etapas 1–4 y retorna los tres $\Delta U$ y $\Delta U_{\text{total}}$). No alterar `paired_obs_comparison` ni `bridge_comparison`. | Ninguno |
| `rsi_r_2/meta_selection.py` | Añadir `select_escape_candidate(escape_pool, tried_sigs) -> Optional[dict]` con la clave $K(c)$. Extender `evaluation_plan(candidates, ..., escape_candidate=None, max_evals=8)` para reservar $1$ plaza en `min(1, len(ord_plan))` solo cuando `escape_candidate is not None`, devolviendo metadatos `escape_slot_index` y `displaced_ordinary_candidate`. Extender `select_winner(..., object_ranking_mode='val_legacy' | 'three_bank_u')`. | Ninguno |
| `rsi_r_2/meta_search.py` | Añadir parámetros `escape_mode='off'` y `escape_tried_sigs=()` a `evolve_policy`. En `meta_candidate_filter`, poblar `escape_pool` deduplicado solo cuando `escape_mode == 'heuristic_v1'` sin alterar el veredicto de `HindsightFilter`. Ejecutar evaluación cortocircuitada de 3 bancos para la entrada con `route == 'escape'` bajo el `Ledger` padre. Al finalizar, calcular `next_escape_tried_sigs` (añadir firma solo si completó evaluación y no ganó; reiniciar a `()` si hubo cambio de incumbente). Registrar telemetría completa de escape. | Ninguno |
| `rsi_r_2/rsi.py` | Añadir `escape_mode: str = 'off'` a `RSIConfig` (serializar solo si `!= 'off'`; validar que `'heuristic_v1'` exige `gate_mode == 'pareto_u'`, `use_val_bridge == True` y `transactional == True`). Transportar `escape_tried_sigs` en el estado de `evolve_generation` (con valor por defecto `()`, reiniciado a `()` al cambiar `policy.id`). | Ninguno |
| `rsi_r_2/campaign.py` | Extender `audit_generation` y `audit_campaign` para comprobar: (1) validez de configuración `escape_mode`, (2) elegibilidad y pureza de `escape_pool` (`object_only`, `insufficient_resolution`, `premature_ancestor_deferrals == 0`), (3) `len(evaluated_candidates) <= max_evals`, (4) verificación aritmética de `escape_3bank_comparison` y del ranking `three_bank_u`, (5) continuidad exacta de `escape_tried_sigs` entre generaciones (reset al cambiar incumbente). | Ninguno |
| `checkpoint_manager.py` | Incluir `escape_mode` dentro de `identity` del diario SQLite (bloqueando la reanudación cruzada entre `F_bridge` y `F_escape`). Persistir `escape_tried_sigs` en el estado serializado de cada fila generacional y verificar su igualdad en el SHA canónico al restaurar. | Fuera de `rsi_r_2/` |
| `run_capped_population.py` | Registrar la variante `F_escape` (`slots_e1`, `batch`, `pareto_u`, `use_val_bridge=True`, `use_stitch=False`, `transactional=True`, `escape_mode='heuristic_v1'`) con cuotas `6.500.000.000` / `72.000.000.000 U`. Propagar `escape_tried_sigs` entre iteraciones y a través de `checkpoint.save(...)` / restauración. | Fuera de `rsi_r_2/` |

---

## 4. Telemetría Obligatoria por Generación

Cada registro `meta_search['escape_telemetry']` (emitido solo cuando `escape_mode != 'off'`) debe registrar explícitamente:

* `pool_detected_count`: total de rechazos `insufficient_resolution` elegibles antes de deduplicar.
* `pool_unique_count`: tamaño del `escape_pool` deduplicado.
* `pool_untried_count`: candidatos disponibles con `sig not in escape_tried_sigs`.
* `selected_candidate`: firma, cuerpo, `nodes`, `changed_slots`, `resolved_count`, `discovery_index` (o `null` si no hubo candidato).
* `plan_position`: índice asignado en `evaluation_plan` (o `null`).
* `displaced_ordinary_sig`: firma del candidato ordinario `#7` desplazado (o `null` si había $\le 7$ ordinarios).
* `evaluation_status`: `'not_scheduled' | 'completed_rejected' | 'completed_accepted' | 'truncated_u_budget'`.
* `stage_reason`: motivo exacto de aceptación o rechazo cortocircuitado.
* `u_spent_escape`: suma exacta de $U$ consumido por la evaluación del candidato de escape (separando la evaluación cacheada del incumbente en el puente, que es compartida).
* `u_deltas`: `{"dev": ..., "val": ..., "bridge": ..., "total": ...}` cuando se completen los bancos correspondientes.
* `won_selection`: booleano indicando si el candidato de escape ganó `select_winner` frente a los candidatos ordinarios y meta.
* `tried_sigs_before` / `tried_sigs_after`: listas ordenadas para trazabilidad y auditoría fría.

---

## 5. Suite de Pruebas Previa a la Corrida Poblacional

Antes de lanzar una sola semilla poblacional de `F_escape`, deben pasar al $100\%$ la regresión histórica (`122/122`), `test_F0.py` (`8/8`), `test_F1_fast.py` (`11/11`), `test_checkpoints.py` (`5/5`) y el nuevo archivo **`diagnostics/test_F_escape.py`** con estos $10$ casos obligatorios:

1. **Paridad exacta con `escape_mode='off'`:** Reejecutar dos generaciones de `F_bridge/60332` con el código nuevo y `escape_mode='off'`, exigiendo identidad de SHA fuerte (`logical`) y `semantic_digest`.
2. **Pureza del filtro de entrada:** Comprobar que `HindsightFilter` conserva `passed=False`, que candidatos con `premature_ancestor_deferrals > 0` o que modifican ranuras meta (`meta_queue`, `library`, `hindsight`) son excluidos del *pool*, y que no existe ninguna dependencia de nombres de operador.
3. **Verificación retrospectiva de los $12$ contrafactuales:** Cargar `autopsia_contrafactual.json` y comprobar que `escape_3bank_comparison` admite exactamente $10/12$ y rechaza exactamente `60344/G14` y `60351/G12` por `escape_val_rejected:occam_gate_bloat`.
4. **Rotación sin bucle infinito (`escape_tried_sigs`):** Simular tres generaciones consecutivas con el mismo incumbente y el mismo *pool* donde `#0` y `#1` fallan y `#2` gana; verificar que se prueban `#0`, `#1`, `#2` en orden y que `escape_tried_sigs` se reinicia a `()` tras la promoción de `#2`.
5. **Agotamiento del *pool*:** Cuando todos los candidatos del *pool* ya están en `escape_tried_sigs`, verificar que no se programa ninguno y el plan ordinario recupera las $8$ plazas.
6. **Cortocircuito y contabilidad $U$:** Verificar que un fallo en `dev` no evalúa `val` ni `val_bridge`, que todo gasto de `escape` se carga al `Ledger` padre y que `U = 576V + 373O + 635L` cuadra al dígito.
7. **Truncamiento transaccional (`u_budget`):** Forzar `BudgetExhausted` a mitad de `val_bridge` del candidato de escape; verificar que el candidato parcial no entra en `select_winner`, que su firma **no** se añade a `escape_tried_sigs` y que `commit_failure == 0`.
8. **Competencia ordinaria vs. escape:** Construir un lote con un ganador ordinario y un ganador de escape ambos válidos; verificar que `select_winner(..., object_ranking_mode='three_bank_u')` selecciona al de mejor cobertura en puente y menor $U_{\text{total}}$, sin sesgo hacia ninguna ruta.
9. **Invariancia a etiquetas ocultas y `PYTHONHASHSEED`:** Alterar etiquetas ocultas fuera de la máscara y variar `PYTHONHASHSEED` (`1` vs `2`), comprobando resultado lógico idéntico.
10. **Checkpoints SQLite e incompatibilidad de variantes:** Reanudar una campaña corta `F_escape` con cortes por generación verificando restauración exacta de `escape_tried_sigs` y confirmar que abrir un diario de `F_bridge` bajo `F_escape` lanza error de identidad explícito.

---

## 6. Protocolo de Ejecución Poblacional y Regla de Decisión (Gate 1)

### 6.1 Lanzamiento limpio en directorio separado

Mantener intactos los $60$ resultados previos (`A_capped`, `H_capped`, `F_bridge`). Ejecutar `F_escape` en un directorio propio (`results_F_escape`) sobre las $20$ semillas diagnósticas `60332–60351`:

```bash
python3 -B -m unittest discover -s rsi_r_2/tests
python3 -B diagnostics/test_F0.py
python3 -B diagnostics/test_F1_fast.py
python3 -B diagnostics/test_checkpoints.py
python3 -B diagnostics/test_F_escape.py

python3 -u -B run_capped_population.py \
  --out results_F_escape \
  --variants F_escape \
  --seeds $(seq 60332 60351) \
  --allow-partial-development \
  --workers 4
```

*(Si se ejecuta en ventanas cortas, añadir `--max-generations-per-job 4` sobre bloques de $4$ semillas utilizando el diario SQLite ya validado).*

### 6.2 Criterios congelados de Gate 1 (sin ajuste a posteriori)

| Indicador (G20, $20$ semillas `60332–60351`) | Umbral obligatorio | Referencia `A_capped` | Referencia `F_bridge` |
| :--- | :---: | :---: | :---: |
| **Transferencia resueltas** | $\ge 83 / 120$ | $84 / 120$ | $86 / 120$ |
| **`transfer_U` agregado** | $\le 11.239.388.593\ U$ (`A + 5%`) | $10.704.179.613\ U$ | $13.103.704.104\ U$ |
| **Promociones regresivas por compresión** | $0$ | — | $0$ |
| **Fallos de cierre transaccional (`commit_failure`)** | $0$ | $0$ | $0$ |
| **Deriva Pico $\to$ G20 en transferencia** | $< 25\%$ ($< 5/20$ semillas) | $4/20$ ($20\%$) | $1/20$ ($5\%$) |
| **Auditoría fría (`diagnostics/audit_capped.py`)** | $0$ fallos en $3$ semillas | — | Pendiente |

Informar además obligatoriamente: `held_solved`, `held_U`, `learning_U`, distribución pareada `F_escape vs A_capped` y `F_escape vs F_bridge`, número total de evaluaciones y promociones de escape, $U$ consumido en ensayos de escape sin retorno y tasa de truncamientos `u_budget`.

### 6.3 Ramas de decisión tras completar `F_escape` (20/20)

* **Si supera los cinco requisitos cuantitativos:**
  1. Ejecutar inmediatamente la auditoría fría `diagnostics/audit_capped.py` sobre $3$ semillas representativas (incluyendo al menos $2$ donde haya ocurrido una promoción de escape).
  2. Evaluar con decisión explícita el cierre del brazo con *Stitch* estricto (`F_escape_stitch`, 20 semillas) o documentar su encaje directo en la memoria contextual del Sprint 2 (dado que ya demostramos que `strict_u` global revierte primitivas contextualmente útiles como `60338/G8`).
  3. **Declarar Gate 1 SUPERADO y abrir Sprint 2** (`contextual_memory.py`, desbloqueo de `mabs_k` y camino directo a la cadena $M_0 \to M_1 \to M_2 \to M_3$ de Fase 2.5).
* **Si NO supera `transfer_U <= 11.239.388.593 U` o cae por debajo de `83/120`:**
  1. Mantener Sprint 2 bloqueado y **no** lanzar variantes con *Stitch*.
  2. Diagnosticar desde `escape_telemetry` cuál de tres causas operó: (a) *hambre de presupuesto* (`truncated_u_budget` en las plazas de escape), (b) *hambre de acceso* (los candidatos de escape elegidos no lograron mejorar `val_bridge`), o (c) *falta de generalización puente $\to$ transferencia* (promociones que bajan `val_bridge` pero suben `transfer`). Solo entonces definir la siguiente intervención acotada.