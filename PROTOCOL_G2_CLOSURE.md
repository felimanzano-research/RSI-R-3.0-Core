# RSI-R-3.0-Core — Protocolo de Actuación: Cierre de Sprint 2 (`R-2.2-G` y Gate 2)

**Fecha:** 1 de diciembre de 2026  
**Fase:** Sprint 2 (`R-2.2-G`: Memoria contextual amortizada y productividad de 2.º orden real)  
**Base congelada:** `RSI_R_3_0_Core_Sprint2_G2_preflight_COMPLETO.zip` (derivado de `F_escape` con Gate 1 `GO` y auditoría fría `3/3` en verde)  
**Semillas autorizadas:** exclusivamente diagnósticas `60332–60351`. Semillas piloto (`65001–65005`) y confirmatorias (`70001–70020`) estrictamente intactas.  
**Objetivo:** Corregir los dos fallos mecánicos detectados en el preflight, integrar los brazos `G2_contextual` y `G2_frozen_meta` a presupuesto $U$ idéntico y someter a veredicto **Gate 2** (ahorro neto amortizado + ventaja causal en trasplante `AA/EA/AE/EE`) para desbloquear la **Fase 2.5 ($M_0 \to M_1 \to M_2 \to M_3$)**.

---

## 1. Invariantes Congelados (No Negociables)

* **Unidad abstracta de trabajo (`F0-events-v3`):**
  $$
  U = 576 \cdot \text{vm\_steps} + 373 \cdot \text{obs\_ops} + 635 \cdot \text{qf\_lia\_ops}
  $$
  `cpu_s` y `rss_mb` son telemetría externa; nunca entran en decisiones de selección ni en Gate 2.
* **Presupuestos poblacionales intactos:** $6.500.000.000\ U$ por generación, $72.000.000.000\ U$ por campaña y reserva transaccional de cierre $\min(250.000.000,\ \lfloor L_{\text{eff}} / 10 \rfloor)$ sobre el mismo `Ledger` padre.
* **Cero fugas de *holdouts*:** Ninguna decisión de admisión, activación contextual o microensayo contrafactual consulta `solved` ni etiquetas ocultas de `held` o `transfer`.
* **Paridad histórica:** Los modos `off` (`F_bridge` y `F_escape`) deben conservar identidad lógica exacta bit a bit y los $80$ resultados previos (`A_capped`, `H_capped`, `F_bridge`, `F_escape`) permanecen inmutables.

---

## 2. Fase A — Micro-cierre de Preflight (Sin Corridas `20×20`)

Antes de cablear población, resolver los dos problemas exactos identificados en los JSON del preflight:

### A.1 Corrección del contrato de activación en `rsi_r_2/contextual_memory.py`

El ensayo de §7 del preflight mostró dos defectos concretos: (1) `abs_1 = op_xor(1, h0)` obtuvo `gain = 0` porque el *baseline* trataba las variables negadas (`n - m`) como primitivas gratuitas, impidiendo activar la única macro que ahorraba $-25{,}0\%$ en `15897ffe9db7d584`; y (2) `abs_0` (aridad $3$) se activó con ganancias marginales ($+83$ a $+166$), encareciendo las tres tareas donde entró por explosión de ramificación y coste de enumeración $M = 9{,}50\text{ M } U$.

**Cambios obligatorios:**

1. **Corregir el *baseline* de literales atómicos:** En `_best_fit`, calcular `baseline` exclusivamente sobre los literales reales de coste mínimo en la gramática base (`0`, `1` y variables positivas $x_j$), **eliminando `n - m`** del *baseline* gratuito. Así, una macro unaria de negación o inversión obtiene `gain > 0` real cuando ajusta mejor que las entradas sin negar.
2. **Control explícito de ramificación (`arity`) y coste de activación $M$:**
   * Incorporar la penalización por aridad en el criterio de activación o acotar la enumeración de proyecciones para macros de aridad $\ge 3$ (p. ej., exigir un margen mínimo de ganancia observable creciente con la aridad o limitar la búsqueda de proyecciones a aridad $\le 2$ en el perfil inicial `contextual_v1`, documentando el límite de forma explícita y genérica, sin nombres de operadores).
   * Conservar el cobro exacto de `obs_ops` y `vm_steps` al `Ledger` padre.
3. **Verificación rápida antes de integrar:** Reejecutar `diagnostics/run_G2_memory_preflight.py` sobre `60332` (y añadir `60336` y `60348` como comprobación diagnóstica de tres semillas) verificando que:
   * `abs_1` (o macros unarias equivalentes) sí se activa cuando aporta ganancia observable.
   * La vista contextual **iguala o reduce** el coste $U$ de ejecución frente a `no_memory` y mantiene ventaja frente a `global` (sin inflar tareas por macros de alta aridad).

### A.2 Dimensionamiento del microensayo contrafactual y trasplantes (`rsi_r_2/productivity_assay.py`)

En el preflight, `real_assay` terminó en `0/2` consistentes por presupuesto demasiado bajo (`task_budget = 80`, `bridge_budget = 120`) y `transplant_preflight` truncó los $4$ brazos (`AA`, `AE`, `EA`, `EE`) en `750 M U` antes de completar `val_bridge`.

**Cambios obligatorios:**

1. **Cuotas realistas precomprometidas (separando ensayo interno y trasplante externo):**
   * **Microensayo interno de promoción (dentro de `evolve_policy`, bajo `SubLedger` ligado al padre):** banco interior disjunto de `dev` ($4$ tareas de entrenamiento + $4$ de validación interior, o $3+3$) con `task_budget = 300`, `bridge_budget = 500`, `assay_learn_u_limit = 900_000_000` y `assay_eval_u_limit = 600_000_000` (ajustable solo antes de congelar la corrida G2, nunca después).
   * **Trasplante causal externo (`diagnostics/transplant.py`, fuera del presupuesto de generación):** `bridge_u_limit = 2_500_000_000` (suficiente para completar las $6$ tareas puente de $w=4$ con `transfer_budget = 900` sin truncar ningún brazo).
2. **Adquisición real de biblioteca dentro del microensayo:** Cuando el candidato modifica la ranura `library`, el ensayo interior debe ejecutar un paso real de descubrimiento/admisión contextual sobre el corpus generado en el ensayo antes de evaluar el resolutor resultante en el puente interior. Así `library`, `hindsight` y `meta_queue` compiten en igualdad de condiciones sin depender de `_calibration_*_fixtures`.
3. **Verificación rápida antes de integrar:** Reejecutar `diagnostics/transplant_preflight.py` y confirmar **`4/4` brazos completados** (`AA`, `AE`, `EA`, `EE` con evaluación puente completa y `0` truncamientos) y un microensayo real con cobertura $> 0$ en puente.

---

## 3. Fase B — Integración Productiva de Sprint 2

Una vez superada la Fase A, cablear las piezas de Sprint 2 en el núcleo y el ejecutor:

| Módulo | Integración productiva exacta |
| :--- | :--- |
| `rsi_r_2/contextual_memory.py` + `phase_law.py` | Añadir registro persistente del catálogo retenido con coste de descubrimiento $D$, evidencia histórica y mantenimiento acumulado $M$ por generación (`retained_catalog`). |
| `rsi_r_2/rsi.py` | Añadir `memory_mode: str = 'off' | 'contextual_v1'`, `active_limit: int = 2`, `freeze_meta: bool = False`, `meta_assay_mode: str = 'fixtures' | 'counterfactual_v1'`. Levantar la prohibición `escape_mode='heuristic_v1'` + `use_stitch=True` **exclusivamente** cuando `memory_mode == 'contextual_v1'`. Reiniciar `escape_tried_sigs` cuando cambie `policy.key` **o** el digest del catálogo retenido. |
| `rsi_r_2/stitch.py` | Habilitar en `G2_contextual` la preservación de ocurrencias en `policy_components_corpus` y validar la admisión de `mabs_k` por productividad fuera de muestra. Usar guardia contextual (evaluada con `active_limit`) en lugar de admisión global ciega para `abs_k`. |
| `rsi_r_2/meta_search.py` | En `G2_contextual`: (1) sustituir `_calibration_library_fixtures` y `_calibration_hindsight_fixtures` en promoción por `run_productivity_assay` bajo `SubLedger`; (2) habilitar `mutation_depth = 2` acotado dentro de la cuota de `24` candidatos para desbloquear composiciones anidadas y `mabs_k`. En `G2_frozen_meta`: aplicar `freeze_meta=True` estricto bloqueando tanto `meta_only` como `joint`. |
| `rsi_r_2/campaign.py` | Conectar `audit_contextual_evaluation` a `audit_generation` y `audit_campaign`: verificar cierre ejecutable, ausencia de llamadas directas a macros no visibles, continuidad de `retained_catalog` ($D/M$) y paridad del microensayo contrafactual. |
| `checkpoint_manager.py` | Incluir `memory_mode`, `freeze_meta` y `meta_assay_mode` en la identidad del diario SQLite; persistir y verificar `retained_catalog` (con $D/M$) y `escape_tried_sigs` en cada fila generacional. |
| `run_capped_population.py` | Registrar exactamente dos nuevos brazos en `CONFIGS`: **`G2_contextual`** y **`G2_frozen_meta`** (ambos sobre la base `F_escape` + `contextual_v1` + `6,5 B / 72 B U`, diferenciados únicamente por la congelación estricta de ranuras meta en `G2_frozen_meta`). |

---

## 4. Fase C — Suite de Regresión Integral Obligatoria

Antes de lanzar una sola semilla poblacional de `G2`, ejecutar en una única corrida continua:

```bash
python3 -B -m unittest discover -s rsi_r_2/tests
python3 -B diagnostics/test_F0.py
python3 -B diagnostics/test_F1_fast.py
python3 -B diagnostics/test_checkpoints.py
python3 -B diagnostics/test_F_escape.py
python3 -B diagnostics/test_G2_memory.py
python3 -B diagnostics/test_G2_assay.py
python3 -B diagnostics/verify_G2_off.py
```

**Requisitos de paso:**
* `100 %` en verde (`122` históricas + `8` F.0 + `11` F.1 + `5` checkpoints + `10` F_escape + suite G2 ampliada con persistencia SQLite de catálogo $D/M$, auditoría contextual integrada y bloqueo `joint` en `G2_frozen_meta`).
* Verificación de DAG sin ciclos ni dependencias externas.
* Paridad exacta en modo `off` sobre `F_bridge/60332/G0` y `F_escape/60332/G0`.

---

## 5. Fase D — Ejecución Poblacional y Trasplantes Causales (`60332–60351`)

### D.1 Corrida pareada `2 × 20` en directorio separado (`results_G2`)

```bash
python3 -u -B run_capped_population.py \
  --out results_G2 \
  --variants G2_contextual G2_frozen_meta \
  --seeds $(seq 60332 60351) \
  --allow-partial-development \
  --workers 4
```

*(En ventanas cortas, usar el diario SQLite con `--max-generations-per-job 4` por bloques de $4$ semillas; los resultados históricos de `A_capped`, `H_capped`, `F_bridge` y `F_escape` no se tocan).*

### D.2 Matriz de trasplantes causales (`diagnostics/transplant.py`)

Sobre las semillas de `G2_contextual` que adquieran mecanismos de segundo orden (promoción en `library`, `hindsight`, `meta_queue` o `mabs_k`), ejecutar los cuatro brazos pareados a idéntico presupuesto $U$ sobre bancos disjuntos:

* **`AA`**: Resolutor ancestral + mecanismo ancestral.
* **`EA`**: Resolutor evolucionado + mecanismo ancestral.
* **`AE`**: Resolutor ancestral + mecanismo evolucionado (**valor causal puro del mecanismo:** `AE − AA`).
* **`EE`**: Resolutor evolucionado + mecanismo evolucionado (**interacción:** `EE − EA`).

---

## 6. Puerta de Salida: Gate 2 y Salto a Fase 2.5 ($M_0 \to M_3$)

| Criterio de Gate 2 (`60332–60351`, G20) | Exigencia |
| :--- | :--- |
| **1. Ahorro neto amortizado en `transfer`** | `G2_contextual` obtiene $\text{ahorro\_neto}_U > 0$ (descontando $D$ y $M$ exactos) y supera tanto a la admisión global histórica (`G_E1`) como a `A_capped` / `F_escape` sin pérdida de cobertura. |
| **2. Ventaja causal de 2.º orden** | Al menos un mecanismo realmente adquirido en `G2_contextual` demuestra ventaja en trasplante (`AE > AA` o `EE > EA`) a presupuesto lógico $U$ idéntico frente a `G2_frozen_meta` / ancestral. |
| **3. Integridad y auditoría fría** | `0` fallos de cierre (`commit_failure`), `0` regresiones de compresión, `0` llamadas a macros no visibles y auditoría fría en verde en al menos $3$ semillas de `G2_contextual` y $3$ de `G2_frozen_meta`. |

### Ramas de decisión tras Gate 2

* **Si Gate 2 da `GO`:** Abrir inmediatamente la **Fase 2.5 (Sprint 3)**: ejecutar la cadena metacognitiva $M_0 \to M_1 \to M_2 \to M_3$ sobre etapas disjuntas $(E_1, E_2, E_3)$ con ablación causal $M_k$ vs. $M_0$ a presupuesto $U$ constante.
* **Si Gate 2 falla en amortización ($D + M$) o en `AE > AA`:** No abrir Fase 2.5 a ciegas; inspeccionar la descomposición de `phase_law.py` ($\rho$, $B_c$, $A_c$, $D$, $M$) y la tasa real de descubrimiento de `mabs_k` para determinar si el techo es de política de activación o de expresividad del sustrato ($w=3 \to 4$ y $12$ rasgos fijos).