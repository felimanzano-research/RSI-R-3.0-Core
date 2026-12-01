# RSI-R-3.0-Core — Enmienda Precomprometida `PROTOCOL_V22_G2_META` (Desbloqueo de Fase B — Sprint 2)

**Fecha:** 1 de diciembre de 2026

**Fase:** Sprint 2 (`R-2.2-G`) — Enmienda formal post-Microcierre A.3

**Base congelada:** `05-RSI_R_3_0_Core_Sprint2_G2_A3_fuentes_y_evidencias.zip` (sobre `F_escape` con Gate 1 `GO` y auditoría fría `3/3` en verde)

**Semillas autorizadas:** Exclusivamente diagnósticas `60332–60351`. Semillas piloto (`65001–65005`) y confirmatorias (`70001–70020`) estrictamente intactas.

## 1. Motivación y Separación Explícita de Objetivos (Sin Maquillaje Retroactivo)

El Microcierre A.3 arrojó dos resultados empíricos concluyentes sobre el sustrato actual ($w = 3 \to 4$, bancos de $6$ tareas):

1. **Seguridad operacional resuelta, amortización objeto no alcanzada:** La memoria contextual con abstención empírica (`contextual_memory.py`) mantiene el sobrecoste recurrente por debajo del $0{,}11\%$ frente a `no_memory` ($0{,}047\%$–$0{,}108\%$) y ahorra $125\text{ M}$–$163\text{ M }U$ en ejecución frente a la admisión global. Sin embargo, validar empíricamente una macro objeto en `val` cuesta $272\text{ M}$–$325\text{ M }U$ ($\approx 10\times$ el descubrimiento $D$) y resulta en balance neto negativo ($0/3$ semillas amortizadas en horizonte de $6$ tareas).

2. **Viabilidad demostrada del microensayo contrafactual de segundo orden:** Sobre un resolutor evolucionado (`F_escape/60332/G20`), el microensayo reducido ($2+2+2$) cierra íntegro en $701{,}00\text{ M }U$ ($10{,}78\%$ del techo generacional de $6{,}5\text{ B }U$) con `2/2` consistentes en puente (`assay_complete = True`, `informative = True`), mientras que la expansión meta a `depth = 2` cuesta apenas $53{,}89\text{ M }U$.

En lugar de alterar retroactivamente el Gate 2 original o seguir afinando macros de circuito en un horizonte corto, esta enmienda separa formalmente dos puertas independientes:

* **`Gate 2-Obj` (Amortización de macros objeto en** $w=3 \to 4$**):** Se registra explícitamente como **NO SATISFECHO** en el horizonte actual de $6$ tareas. La memoria contextual se conserva como módulo seguro, auditable y con abstención conservadora por defecto (daño $\approx 0$), sin forzar su adquisición en cada generación.

* **`Gate 2-Meta` (Productividad causal de mecanismos generacionales):** Abre inmediatamente las Fases B, C y D de Sprint 2 centrando la evolución de segundo orden en mecanismos que amortizan su coste a lo largo de múltiples generaciones y candidatos: **`hindsight`, `meta_queue` y metaprimitivas `mabs_k`** (`mutation_depth = 2` acotado + preservación de ocurrencias en `policy_components_corpus`).

## 2. Invariantes Congelados (No Negociables)

* **Tarifa lógica abstracta (`F0-events-v3`):**
  

  $$
  U = 576 \cdot \text{vm\_steps} + 373 \cdot \text{obs\_ops} + 635 \cdot \text{qf\_lia\_ops}
  $$

  
  `cpu_s` y `rss_mb` son telemetría operativa externa; nunca entran en decisiones de selección ni en `Gate 2-Meta`.

* **Presupuestos poblacionales intactos:** $6.500.000.000\ U$ por generación, $72.000.000.000\ U$ por campaña y reserva transaccional de cierre $\min(250.000.000,\ \lfloor L_{\text{eff}} / 10 \rfloor)$ sobre el mismo `Ledger` padre.

* **Cero fugas de *holdouts*:** Ninguna decisión de admisión, selección o microensayo consulta `solved`, etiquetas ocultas, `held` ni `transfer`.

* **Paridad histórica:** Los modos `off` (`F_bridge` y `F_escape`) conservan identidad lógica exacta bit a bit y los $80$ resultados previos permanecen inmutables.

## 3. Especificación de Fase B — Integración Productiva (`G2_meta` vs. `G2_frozen_meta`)

### 3.1 Optimización determinista del microensayo interno (`rsi_r_2/productivity_assay.py`)

El perfilado de A.3 mostró que el $70{,}03\%$ del coste inicial del microensayo procedía de evaluar `inc_dev` e `inc_val` por duplicado en ambas ramas (`reference` y `candidate`).

* **Evaluación compartida de referencia inicial:** Cuando ambas ramas parten de idénticas ranuras objeto (`snapshot[:3]`), idéntica biblioteca retenida y misma política de activación inicial (el caso general al evaluar mecanismos `hindsight`, `meta_queue` o `mabs_k`), `inc_dev` e `inc_val` se evalúan **una sola vez** bajo el `Ledger` padre (cargando su coste real completo) y se inyectan como `incumbent_dev_summary` e `incumbent_val_summary` en ambas llamadas a `evolve_policy`.

* **Régimen de activación y cuotas del microensayo interno:**

  * Se invoca exclusivamente cuando el resolutor incumbente ya alcanza cobertura positiva en `dev` (evitando quemar presupuesto sobre `ANCESTOR` en `G0` antes de la primera promoción objeto).

  * Configuración congelada: `2 + 2` tareas interiores ($w = 3$, disjuntas de `dev/val/held` de la generación), `2` tareas puente interiores ($w = 4$, disjuntas de `val_bridge` y `transfer`), `task_budget = 150`, `bridge_budget = 350`, `anytime_refine_budget = 40`, `mutation_depth = 2`, `meta_budget = 20`, `meta_limit = 24`, `max_evals = 2`.

  * Topes por rama bajo `SubLedger` ligado al padre: `300 M U` aprendizaje + `205 M U` puente (techo conjunto $\le 1.200\text{ M }U$).

  * **Regla fail-closed:** Solo un ensayo con `assay_complete == True` y `informative == True` (cobertura puente $> 0$ y cero truncamientos en ambas ramas) puede autorizar una promoción de segundo orden. Se exige cobertura puente no inferior ($C_{\text{bridge}}(c) \ge C_{\text{bridge}}(r)$) y ahorro estricto de coste puente ($U_{\text{bridge}}(c) < U_{\text{bridge}}(r)$) o ganancia estricta de cobertura sin aumento de $U_{\text{bridge}}$.

### 3.2 Contratos por módulo

| Módulo | Integración productiva exacta | 
| ----- | ----- | 
| `rsi_r_2/rsi.py` | Añadir a `RSIConfig` (serializados solo cuando difieren de los valores históricos): `meta_assay_mode: str = 'legacy'` (`'legacy' | 'real_v1'`), `freeze_meta: bool = False`, `preserve_policy_occurrences: bool = False`, `meta_mutation_depth: int = 1`, `memory_mode: str = 'off'` (`'off' | 'contextual_abstaining'`). Validar compatibilidad con `escape_mode = 'heuristic_v1'`. | 
| `rsi_r_2/meta_search.py` | (1) En `meta_assay_mode == 'real_v1'`, sustituir `_calibration_hindsight_fixtures` / `_calibration_library_fixtures` en promoción por `run_productivity_assay` bajo `SubLedger` con `inc_dev/inc_val` compartido cuando proceda. (2) En `freeze_meta == True`, bloquear estrictamente toda mutación meta (tanto `meta_only` como `joint`). (3) Habilitar `meta_mutation_depth = 2` acotado dentro de la cuota `meta_limit = 24` para desbloquear composiciones anidadas y `mabs_k`. | 
| `rsi_r_2/stitch.py` | Propagar `preserve_policy_occurrences = True` en `G2_meta` para `policy_components_corpus`, permitiendo descubrir y certificar `mabs_k` reales cuando existan subárboles compartidos entre ranuras/políticas. Mantener `use_stitch = False` para primitivas objeto globales (conservando `contextual_memory` con abstención si se habilita). | 
| `rsi_r_2/campaign.py` | Extender `audit_generation` y `audit_campaign` para verificar: (1) validez de los nuevos campos de `RSIConfig`, (2) bloqueo estricto de `meta_only` y `joint` en `G2_frozen_meta`, (3) integridad aritmética, disjunción de bancos y regla fail-closed del microensayo `real_v1`, y (4) ausencia de fugas de `held`/`transfer`. | 
| `checkpoint_manager.py` | Incluir `meta_assay_mode`, `freeze_meta`, `preserve_policy_occurrences`, `meta_mutation_depth` y `memory_mode` en `identity` del diario SQLite, impidiendo reanudaciones cruzadas entre variantes. | 
| `run_capped_population.py` | Registrar exactamente dos nuevos brazos en `CONFIGS` (ambos sobre la base `F_escape` + `6,5 B / 72 B U`, en directorio propio `results_G2_meta`): **`G2_meta`** (`meta_assay_mode = 'real_v1'`, `freeze_meta = False`, `preserve_policy_occurrences = True`, `meta_mutation_depth = 2`) y **`G2_frozen_meta`** (idéntico en base objeto/escape, con `freeze_meta = True`). | 

## 4. Fase C — Suite de Regresión Integral Obligatoria

Antes de ejecutar una sola semilla poblacional de `G2_meta` o `G2_frozen_meta`, ejecutar en una corrida limpia y verificar el $100\%$ en verde:

```
python3 -B -m unittest discover -s rsi_r_2/tests
python3 -B diagnostics/test_F0.py
python3 -B diagnostics/test_F1_fast.py
python3 -B diagnostics/test_checkpoints.py
python3 -B diagnostics/test_F_escape.py
python3 -B diagnostics/test_G2_A3.py
python3 -B diagnostics/test_G2_meta_integration.py
python3 -B diagnostics/verify_G2_off.py F_bridge
python3 -B diagnostics/verify_G2_off.py F_escape

```

**Requisitos de paso:**

* Regresión histórica completa (`122/122`) + `F0` (`8/8`) + `F1` (`11/11`) + `checkpoints` (`5/5`) + `F_escape` (`10/10`) + `G2_A3` (`7/7`) + nueva suite `test_G2_meta_integration.py` (cubriendo `inc_dev/inc_val` compartido, bloqueo `meta_only + joint` en `G2_frozen_meta`, regla fail-closed de `real_v1`, auditoría de campaña y compatibilidad SQLite).

* DAG acíclico sin dependencias externas.

* Paridad exacta en modo `off` sobre `F_bridge/60332/G0` y `F_escape/60332/G0`.

## 5. Fase D — Corrida Poblacional y Trasplante Causal `AA/EA/AE/EE`

### 5.1 Ejecución pareada (`2 × 20` semillas `60332–60351`)

```
python3 -u -B run_capped_population.py \
  --out results_G2_meta \
  --variants G2_meta G2_frozen_meta \
  --seeds $(seq 60332 60351) \
  --allow-partial-development \
  --workers 4

```

*(En ventanas cortas, usar el diario SQLite con `--max-generations-per-job 4` por bloques de* $4$ *semillas).*

### 5.2 Trasplante causal externo a igual presupuesto $U$ (`diagnostics/transplant_G2_meta.py`)

Sobre todas las semillas de `G2_meta` que hayan promovido al menos un mecanismo de segundo orden real (`hindsight`, `meta_queue` o `mabs_k` aprobado por microensayo `real_v1`), ejecutar la matriz $2 \times 2$ con la cuota externa validada en A.2 (`bridge_u_limit = 2.500.000.000 U`, `0` truncamientos):

* **`AA`**: Resolutor ancestral + mecanismo ancestral ($M_0$).

* **`EA`**: Resolutor evolucionado + mecanismo ancestral ($M_0$).

* **`AE`**: Resolutor ancestral + mecanismo adquirido ($M_1$) $\implies$ **efecto causal puro:** $\Delta_{\text{meta}} = \text{AE} - \text{AA}$.

* **`EE`**: Resolutor evolucionado + mecanismo adquirido ($M_1$) $\implies$ **interacción:** $\text{EE} - \text{EA}$.

## 6. Puerta de Salida: `Gate 2-Meta` y Decisión hacia Fase 2.5 ($M_0 \to M_3$)

| Criterio congelado de `Gate 2-Meta` (`60332–60351`, G20) | Exigencia | 
| ----- | ----- | 
| **1. No-inferioridad operativa en `transfer`** | `G2_meta` mantiene $\ge 83/120$ tareas resueltas y `transfer_U` $\le 11.239.388.593\ U$ (sin regresión frente al listón de Gate 1). | 
| **2. Adquisición real de 2.º orden** | Al menos $3$ semillas de `G2_meta` promueven mecanismos de segundo orden (`hindsight`, `meta_queue` o `mabs_k`) aprobados por microensayo real `real_v1` (cero uso de *fixtures*). | 
| **3. Ventaja causal verificada en trasplante** | Al menos un mecanismo realmente adquirido demuestra ventaja causal estricta a igual presupuesto $U$ en trasplante externo (`AE > AA` o `EE > EA` en cobertura puente o reducción de $U_{\text{bridge}}$ con igual cobertura, con $0$ truncamientos). | 
| **4. Integridad y auditoría fría** | `0` fallos de cierre (`commit_failure`), `0` mutaciones meta en `G2_frozen_meta` y auditoría fría en verde en $3$ semillas de `G2_meta` y $3$ de `G2_frozen_meta`. | 

### Ramas de decisión

* **Si `Gate 2-Meta` da `GO`:** Abrir inmediatamente la **Fase 2.5 (Sprint 3)**: encadenar $M_0 \to M_1 \to M_2 \to M_3$ sobre etapas disjuntas $(E_1, E_2, E_3)$ con controles causales $M^{\text{ctrl}}$ a igual presupuesto $U$.

* **Si `Gate 2-Meta` falla en el criterio 2 o 3 (cero promociones meta productivas o `AE == AA`):** Quedará demostrado empíricamente que el cuello de botella real ya no es el presupuesto ni el filtro, sino la **expresividad representacional** de las $6$ ranuras y $12$ rasgos fijos en $w = 3 \to 4$. En ese caso se detiene la iteración en el sustrato actual y se abre directamente la decisión arquitectónica de ampliar observadores sintetizables (`feature_synthesis`) o escalar a un dominio simbólico más rico.