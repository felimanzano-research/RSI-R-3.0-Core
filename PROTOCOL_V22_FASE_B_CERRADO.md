# RSI-R-3.0-Core — Especificación Cerrada de Integración: Fase B (`V22` / `G2_meta`)

**Fecha:** 1 de diciembre de 2026

**Fase:** Sprint 2 (`R-2.2-G`) — Integración productiva de `G2_meta` y `G2_frozen_meta`

**Base congelada:** Microcierre A.3 (`SHA256SUMS_G2_A3.txt`, 449 entradas) + actualización diagnóstica `07-RSI_R_3_0_Core_Sprint2_V22_referencia_compartida.zip` (`DIFF_A3_V22_SHARED.patch`)

**Semillas autorizadas:** Exclusivamente diagnósticas `60332–60351`. Semillas piloto (`65001–65005`) y confirmatorias (`70001–70020`) estrictamente intactas.

## 1. Propósito y Alcance

El diagnóstico de referencia compartida confirmó que `run_meta_productivity_assay_shared` + `real_v1_verdict` cierra un microensayo real completo en $603{,}55\text{ M }U$ ($9{,}29\%$ del techo generacional de $6{,}5\text{ B }U$), ahorrando $96{,}08\text{ M }U$ sin alterar las observaciones ni filtrar etiquetas ocultas.

Esta especificación cierra los **cinco contratos pendientes de Fase B** y las **tres salvaguardas técnicas** necesarias para integrar `G2_meta` y `G2_frozen_meta` de una sola vez, validar la Fase C completa y pasar directamente a la evaluación poblacional de `Gate 2-Meta`.

### Invariantes congelados (no negociables)

* **Tarifa lógica (`F0-events-v3`):**
  $$
  U = 576 \cdot \text{vm\_steps} + 373 \cdot \text{obs\_ops} + 635 \cdot \text{qf\_lia\_ops}
  $$
* **Cuotas poblacionales:** $6.500.000.000\ U$ por generación, $72.000.000.000\ U$ por campaña y reserva de cierre $\min(250.000.000,\ \lfloor L_{\text{eff}} / 10 \rfloor)$ sobre el mismo `Ledger` padre.
* **Paridad histórica (`off`):** Los modos históricos (`F_bridge`, `F_escape`) no serializan ningún campo nuevo en `RSIConfig`, en el estado ni en las trazas, preservando identidad lógica bit a bit.
* **Cero fugas:** Ninguna decisión de admisión, ranking o microensayo consulta `solved`, etiquetas ocultas, `held` ni `transfer`.

## 2. Tres Salvaguardas Técnicas Cerradas Antes de Codificar

1. **Preservación de `mabs_k` con referencia compartida:**
   * En lugar de expandir macros con `compose_mechanism` (que altera el coste $U$ real de las `mabs_k`), la composición intrageneracional conserva `snapshot.components[:3]` **sin expandir** y liga las ranuras meta del mecanismo conservando sus códigos ejecutables en `extra_ops`.
   * Se permite compartir `inc_dev` e `inc_val` entre referencia y candidato siempre que: (a) las tres ranuras objeto iniciales sean idénticas, (b) las definiciones objeto/meta invocadas por esas tres ranuras sean idénticas y (c) el contexto de activación objeto (`active_limit`) sea idéntico. Esto permite compartir referencia incluso al evaluar una nueva `mabs_k` (`lib_old` vs. `lib_new`), ya que el `snapshot` inicial aún no la invoca.
2. **Guardia barata contra el truncamiento ancestral (`0 U`):**
   * Antes de invocar `run_meta_productivity_assay_shared` en `meta_search.py` o en `rsi.py`, comprobar `inc_dev['consistent'] > 0`.
   * Si `inc_dev['consistent'] == 0` (estado ancestral sin resolutor funcional), el ensayo falla en cerrado inmediatamente con coste $0\ U$ y motivo `real_v1:skipped_zero_dev_coverage`, evitando quemar los $190\text{ M }U$ de la reserva compartida en `G0`.
3. **Filtrado de candidatos estériles en `library` cuando la adquisición objeto está apagada:**
   * En `G2_meta` (`use_stitch = False` para objeto), si un candidato `meta_only` modifica exclusivamente la ranura `library` (sin cambiar `hindsight` ni `meta_queue`), no se lanza el microensayo de $603\text{ M }U$; se rechaza con motivo explícito `real_v1:inactive_library_slot` para no desperdiciar presupuesto en empates garantizados.

## 3. Contratos Exactos por Módulo

| Módulo | Modificación exacta y contrato |
| :--- | :--- |
| `rsi_r_2/productivity_assay.py` | Extender `run_meta_productivity_assay_shared` para: (1) aceptar bibliotecas meta no vacías preservando definiciones ejecutables (`mabs_k`) sin inlining; (2) validar la condición de compartición exacta de `inc_dev`/`inc_val` (si difieren, caer a evaluación separada con el mismo `Ledger` padre); (3) generar bancos interiores `2+2+2` disjuntos de los bancos reales de la generación `(seed, g)` actual (sal dedicada `g2_meta_inner_v1:{seed}:{g}`, excluyendo IDs y tablas de `dev`, `val`, `val_bridge`, `held` y `transfer` de esa generación). Conservar intactas las cuotas (`190 M` compartida, `300 M` aprendizaje × 2, `205 M` puente × 2, techo conjunto `1.200 M U`) y `real_v1_verdict` fail-closed. |
| `rsi_r_2/meta_selection.py` | Extender `select_winner(..., second_order_mode='legacy' \| 'real_v1')`. En modo `'real_v1'`, los candidatos `meta_only` aceptados se ordenan por `(-bridge_consistent_cand, delta_bridge_U, bridge_U_cand, policy_nodes, eval_index)` (sin depender de `improved_slots` de *fixtures*). Mantener intacta la alternancia histórica objeto/meta y el ranking `'three_bank_u'` de `F_escape` para objeto y `joint`. |
| `rsi_r_2/meta_search.py` | Añadir parámetros `second_order_mode='legacy'`, `freeze_meta=False`, `meta_mutation_depth=1`. (1) Cuando `freeze_meta=True`, bloquear en el filtro toda modificación de ranuras meta (tanto `meta_only` como `joint`). (2) Cuando `second_order_mode='real_v1'`, sustituir `evaluate_second_order_gain` (fixtures) para `meta_only` y `joint` por `run_meta_productivity_assay_shared` + `real_v1_verdict`, aplicando la guardia `inc_dev['consistent'] > 0` y el filtro `real_v1:inactive_library_slot`. (3) Permitir `meta_mutation_depth=2` acotado dentro de `meta_limit=24` únicamente en `G2_meta`. (4) Registrar telemetría explícita `real_v1_assay` (costes por subcuenta, `assay_complete`, `informative`, `verdict`, `reason`). |
| `rsi_r_2/stitch.py` + `rsi_r_2/rsi.py` | Añadir a `RSIConfig` (serializados solo si difieren del valor por defecto): `second_order_mode='legacy'`, `freeze_meta=False`, `meta_stitch_mode='off'` (`'off' \| 'mabs_real_v1'`), `preserve_policy_occurrences=False`, `meta_mutation_depth=1`. En `rsi.py::guarded_library_step`, desacoplar la adquisición meta (`meta_stitch_mode='mabs_real_v1'`) de `use_stitch=False`: cuando `meta_stitch_mode='mabs_real_v1'` y `not freeze_meta`, extraer candidatos `mabs_k` desde `policy_archive` con `preserve_occurrences=True`, certificarlos bajo el `Ledger` padre y someter la biblioteca candidata (`lib_new` vs. `lib_old`) a `run_meta_productivity_assay_shared` + `real_v1_verdict`; revertir si falla o trunca. |
| `rsi_r_2/campaign.py` | Extender `audit_generation` y `audit_campaign` para validar: (1) configuración de los nuevos campos; (2) `0` mutaciones meta (`meta_only`, `joint` y `mabs_k`) cuando `freeze_meta=True`; (3) disjunción de IDs, identidades de contadores/U, cuotas y veredicto fail-closed de cada `real_v1_assay` (tanto en `meta_search` como en `meta_stitch_mode`); (4) reconstrucción exacta de `select_winner` bajo `'real_v1'`. Mantener la rama `legacy` intacta. |
| `checkpoint_manager.py` | Incluir los cinco nuevos campos de `RSIConfig` en `identity` del diario SQLite (bloqueando reanudación cruzada entre `F_escape`, `G2_meta` y `G2_frozen_meta`). |
| `run_capped_population.py` | Registrar en `CONFIGS` exactamente dos brazos nuevos sobre la base `F_escape` (`6,5 B / 72 B U`, directorio `results_G2_meta`): **`G2_meta`** (`second_order_mode='real_v1'`, `freeze_meta=False`, `meta_stitch_mode='mabs_real_v1'`, `preserve_policy_occurrences=True`, `meta_mutation_depth=2`) y **`G2_frozen_meta`** (`second_order_mode='legacy'`, `freeze_meta=True`, `meta_stitch_mode='off'`, `preserve_policy_occurrences=False`, `meta_mutation_depth=1`). |

## 4. Fase C — Suite de Regresión Integral Obligatoria

Antes de lanzar ninguna semilla poblacional, crear `diagnostics/test_G2_meta_integration.py` (8 casos mínimos) y ejecutar en una sola corrida continua:

1. **Bloqueo estricto `G2_frozen_meta`:** verificar que `freeze_meta=True` rechaza `meta_only`, `joint` y adquisición `mabs_k`.
2. **Guardia ancestral (`0 U`):** verificar que con `inc_dev['consistent'] == 0` el microensayo retorna `real_v1:skipped_zero_dev_coverage` consumiendo `0 U`.
3. **Filtro de `library` inactiva:** verificar que un candidato `meta_only` que solo altera `library` con adquisición objeto apagada retorna `real_v1:inactive_library_slot` sin ejecutar el ensayo.
4. **Preservación de `mabs_k` sin inlining:** verificar que una biblioteca con `mabs_0` certificada se ejecuta conservando su código en `extra_ops` y comparte `inc_dev`/`inc_val` cuando las ranuras objeto iniciales coinciden.
5. **Disjunción generacional de bancos interiores:** comprobar sobre varias generaciones `(seed, g)` que los bancos `2+2+2` no solapan IDs ni tablas con `dev`, `val`, `val_bridge`, `held` ni `transfer`.
6. **Ranking `select_winner` bajo `'real_v1'`:** verificar selección determinista sin `improved_slots` y preservación de la alternancia objeto/meta.
7. **Auditoría y pruebas negativas:** verificar que `audit_generation` y `audit_campaign` aceptan trazas válidas de `G2_meta`/`G2_frozen_meta` y rechazan registros manipulados (promoción con `assay_complete=False`, mutación meta en `G2_frozen_meta` o cuotas excedidas).
8. **Checkpoints SQLite e incompatibilidad cruzada:** reanudar una campaña corta `G2_meta` con cortes por generación y distintos `PYTHONHASHSEED`, verificando identidad lógica fuerte y rechazo al abrir un diario `F_escape` bajo `G2_meta`.

```bash
python3 -B -m unittest discover -s rsi_r_2/tests
python3 -B diagnostics/test_F0.py
python3 -B diagnostics/test_F1_fast.py
python3 -B diagnostics/test_checkpoints.py
python3 -B diagnostics/test_F_escape.py
python3 -B diagnostics/test_G2_A3.py
python3 -B diagnostics/test_v22_shared_diagnostic.py
python3 -B diagnostics/test_G2_meta_integration.py
python3 -B diagnostics/verify_G2_off.py F_bridge
python3 -B diagnostics/verify_G2_off.py F_escape
```

**Condición de paso de Fase C:** `100 %` en verde (incluyendo `122/122` históricas y verificación de DAG acíclico sin dependencias externas) + paridad bit a bit en `F_bridge/60332/G0` y `F_escape/60332/G0`.

## 5. Fase D — Población `G2_meta` vs. `G2_frozen_meta` y Criterio `Gate 2-Meta`

### 5.1 Ejecución pareada (`2 × 20` semillas `60332–60351`)

```bash
python3 -u -B run_capped_population.py \
  --out results_G2_meta \
  --variants G2_meta G2_frozen_meta \
  --seeds $(seq 60332 60351) \
  --allow-partial-development \
  --workers 4
```

### 5.2 Trasplantes causales externos (`diagnostics/transplant_G2_meta.py`)

Sobre todas las semillas de `G2_meta` que promuevan al menos un mecanismo de segundo orden real (`hindsight`, `meta_queue` o `mabs_k`), ejecutar `AA`, `EA`, `AE`, `EE` con la cuota externa validada (`bridge_u_limit = 2.500.000.000 U`, `0` truncamientos).

### 5.3 Dictamen `Gate 2-Meta` y alcance de inferencia

| Criterio `Gate 2-Meta` (`60332–60351`, G20) | Umbral obligatorio |
| :--- | :--- |
| **1. No-inferioridad en `transfer`** | `transfer_solved >= 83/120` y `transfer_U <= 11.239.388.593 U` |
| **2. Adquisición real de 2.º orden** | `>= 3` semillas de `G2_meta` con promoción aprobada por `real_v1` (cero *fixtures*) |
| **3. Ventaja causal en trasplante** | Al menos un mecanismo adquirido logra `AE > AA` o `EE > EA` a igual $U$ (`0` truncamientos) |
| **4. Integridad y auditoría fría** | `0` `commit_failure`, `0` mutaciones meta en `G2_frozen_meta`, auditoría fría en verde en `3 + 3` semillas |

* **Si da `GO`:** abrir inmediatamente **Fase 2.5 (Sprint 3)**: cadena metacognitiva $M_0 \to M_1 \to M_2 \to M_3$ sobre etapas disjuntas $(E_1, E_2, E_3)$.
* **Si da `NO-GO` (cero promociones productivas o `AE == AA`):** no afirmar imposibilidad general de expresividad; informar por separado tasas de acceso, ensayos saltados (`skipped_zero_dev_coverage`, `inactive_library_slot`), truncamientos, ensayos no informativos y variedad de candidatos para acotar exactamente si el límite reside en el protocolo/presupuesto o en el sustrato representacional de `6` ranuras y `12` rasgos.