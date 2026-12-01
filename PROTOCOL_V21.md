# Protocolo Operativo Ágil y Agnóstico de Hardware: Rumbo Directo a la Cadena $M_0 \to M_3$

**Versión:** 2.1 (Enmienda de Agilidad e Invariancia de Hardware) · 30 de noviembre de 2026  
**Contexto de ejecución:** Entorno heterogéneo alterno (Nube con CPU variable / Sistema local).  
**Objetivo estratégico:** Cortar de raíz la parálisis metrológica por diferencias de microarquitectura, cruzar con máxima agilidad las Fases 1 y 2 sin perder un ápice de rigor causal, y someter cuanto antes a veredicto empírico la cadena metacognitiva $M_0 \to M_1 \to M_2 \to M_3$ (Fase 2.5).

---

## 0. Decisión Arquitectónica Clave: Fin de la Calibración contra `cpu_ns`

Si el experimento alterna entre CPUs desconocidas en la nube (AMD EPYC, Intel Xeon, instancias compartidas) y máquinas locales, **exigir que $U / \text{cpu}_{\text{ns}} \approx 1$ es metodológicamente inválido y científicamente contraproducente**: convierte la unidad lógica determinista en rehén del *scheduler* del hipervisor, la caché L3 y el escalado de frecuencia.

En ciencias de la computación (modelos RAM, complejidad de oráculos, *gas* en máquinas virtuales deterministas), la equidad entre algoritmos en hardware heterogéneo se garantiza mediante un **Modelo de Coste Abstracto Fijo**, no persiguiendo nanosegundos físicos.

### Regla de Desbloqueo Inmediato (Enmienda Formal F.0 $\to$ F.1)
1. **Congelación definitiva de `U` como Unidad Abstracta de Trabajo (`F0-events-v3`):**
   Se adopta permanentemente y sin nuevas rondas de recalibración:
   $$U = 576 \cdot \text{vm\_steps} + 373 \cdot \text{obs\_ops} + 635 \cdot \text{qf\_lia\_ops}$$
   Sus pesos quedan fijados como **tarifa algorítmica canónica** (derivada originalmente de la máquina de referencia, pero desde este instante independiente del reloj físico).
2. **Papel de `cpu_s` y `rss_mb`:** Pasan a ser estrictamente telemetría operativa de infraestructura (para dimensionar *workers* y memoria), **jamás criterio de bloqueo (`NO-GO`) ni de promoción**.
3. **Reutilización directa del 100 % de `F.0-AH`:** Las 40 campañas ya medidas (`800` generaciones de `A` y `H`) son **100 % válidas** en cualquier máquina local o en la nube porque `(vm_steps, obs_ops, qf_lia_ops)` son invariantes bit a bit entre arquitecturas (`5/5` y `6/6` reproducidos en Xeon frente a EPYC).
4. **Cierre pragmático de las `-19 obs_ops` en `A/60332/G1`:** Representan un `-0,00034 %` en un *script* externo de reproducción aislada mientras `run_metered_population.py` ya verificó paridad semántica `40/40`. No se invierte ni una hora más en *scripts* diagnósticos de `1.A`; la campaña real es la única fuente de verdad.

**Estado de `1.A` bajo esta enmienda:** **SUPERADO (`GO` inmediato a código productivo).**

---

## 1. Hoja de Ruta Comprimida hacia Fase 2.5 ($M_0 \to M_3$)

Eliminamos brazos redundantes y bucles de recalibración. Cada paso construye exclusivamente lo necesario para desbloquear el siguiente eslabón causal:

| Sprint | Hito | Qué se implementa (mínimo quirúrgico) | Matriz experimental reducida (`60332–60351`) | Tiempo / Coste estimado |
| :--- | :--- | :--- | :--- | :--- |
| **Sprint 1** | **Fase 1 (`R-2.2-F`)** | `u_budget` transaccional + `F.1` (Pareto) + `F.2` (`val_bridge` $w+1$) + `F.3` (guardia *Stitch*) | **Solo 4 brazos** (`A_cap`, `H_cap`, `F_bridge`, `F_bridge_stitch`) en lugar de 8 | ~1 corrida poblacional |
| **Sprint 2** | **Fase 2 (`R-2.2-G`)** | Biblioteca contextual (`ActiveLibrary`), `mutation_depth = 2` acotado (`mabs_k`) y reemplazo de *fixtures* meta por ensayo real en `val_bridge` | **2 brazos** (`G2_contextual`, `G2_frozen_meta`) + trasplante `AA/EA/AE/EE` | ~1 corrida poblacional + trasplante |
| **Sprint 3** | **Fase 2.5 (El Veredicto)** | Bucle encadenado de mecanismos $M_0 \to M_1 \to M_2 \to M_3$ a igual presupuesto $U$ sobre bancos disjuntos | Ensayo directo de cadena metacognitiva + ablación causal $M_k$ vs $M_0$ | **Veredicto científico central** |

*Nota de agilidad:* `F_dom` (regularización heurística sobre `QF_LIA`) y los sub-brazos intermedios (`F_pareto`, `G_capped`) se **posponen como ablaciones opcionales** solo si `F_bridge` no bastara por sí solo. En Fase 0 ya demostramos que el problema es de escala ($w=3 \to w=4$), por lo que `val_bridge` + Pareto es la solución directa y limpia.

---

## 2. Sprint 1 — Ejecución Ágil de Fase 1 (`F.1–F.3` y Gate 1)

### Paso 1.1 — Truncamiento Limpio por Presupuesto $U$ (`u_budget`)
En lugar de abortar campañas al agotar $U$, implementar cierre transaccional en `rsi.py` / `meta_search.py`:
* **Cuotas fijas universales (idénticas en nube y local):**
  * `generation_u_limit = 6_500_000_000` (`6,5 B U`)
  * `campaign_u_limit = 72_000_000_000` (`72,0 B U`)
* **Conducta al saltar `BudgetExhausted`:**
  1. Se descarta únicamente el candidato o paso de biblioteca que estaba a mitad de evaluación.
  2. Se elige ganador con `select_winner` entre los candidatos ya evaluados íntegramente en esa generación; si no hay ninguno, se mantiene el `incumbent` (`no_improving_candidate:u_budget`).
  3. La campaña avanza normalmente a la siguiente generación (o emite pasos de coste `0` manteniendo el `incumbent` si se alcanzó `campaign_u_limit`).

### Paso 1.2 — Las Tres Compuertas en un Único Parche Limpio
1. **`F.1` — Compuerta Pareto (`tasks.py::paired_obs_comparison`, `gate_mode='pareto_u'`):**
   * Prohibir promociones por `dag_parsimony_gain` o `ast_compression_gain` si $\Delta \text{expansions} > 0$ o $\Delta U_{\text{bank}} > 0$. (`legacy` conservado por bandera).
2. **`F.2` — Banco Puente `val_bridge` (`task_families.py`, `rsi.py`):**
   * Banco fijo por semilla de anchura $w+1$ (`w=4`), `6` tareas, sal `'val_bridge_v1'`, verificado disjunto en tabla de verdad respecto a `dev`, `val`, `held` y `transfer`.
   * Evaluado **únicamente** para los pocos candidatos objeto que ya superaron `dev` y `val_near` (coste mínimo en $U$, cargado al `Ledger` de aprendizaje).
   * Exige no-regresión observacional ($\Delta \text{consistent}_{\text{bridge}} \ge 0$) y, a igual consistencia, $\Delta U_{\text{bridge}} \le 0$ y $\Delta \text{exp}_{\text{bridge}} \le 0$.
3. **`F.3` — Guardia Estricta de *Stitch* (`rsi.py::check_library_val_guard`, `strict_u`):**
   * Eliminar `val_non_regressing` con ganancia nula. Exigir ganancia estricta en `val_near` ($\Delta \text{comp} < 0$ o $\Delta \text{consistent} > 0$), sobrecoste $\Delta U_{\text{val}} \le +10\%$ y no-regresión en `val_bridge` ($\Delta \text{consistent}_{\text{bridge}} \ge 0$, $\Delta U_{\text{bridge}} \le +5\%$).

### Paso 1.3 — Verificación Rápida y Matriz Esencial `4 × 20`
1. Correr en una sola ejecución la suite histórica + un único archivo de tests nuevos (`diagnostics/test_F1_fast.py` cubriendo `u_budget`, Pareto, disjunción `val_bridge` y guardia `strict_u`):
   ```bash
   python3 -B -m unittest discover -s rsi_r_2/tests
   python3 -B diagnostics/test_F1_fast.py
   ```
2. Ejecutar únicamente los **4 brazos esenciales** sobre `60332–60351` (repartibles libremente entre nube y máquina local gracias al determinismo de $U$):
   * **`A_capped`**: `A_R21_no_stitch` con techos `6,5 B / 72 B U` *(Nota: dado que en `F.0-AH` el máximo de `A` fue `6,491 B/gen` y `64,25 B/campaña`, `A_capped` es idéntico a `A` medido; un script puede verificar que `0/400` generaciones superan el límite y reutilizar los resultados sin gastar CPU).*
   * **`H_capped`**: `H_E1_no_stitch` con techos `6,5 B / 72 B U` *(solo necesita reejecutar las `2` semillas que superaron el límite en `F.0-AH`: `60342` y `60349`; las otras `18` semillas ya están por debajo de `6,5 B/gen` y `70,48 B/camp` y son reutilizables tras verificación de hash)*.
   * **`F_bridge`**: `slots_e1` + `pareto_u` + `val_bridge`, sin *Stitch* (`20` semillas nuevas).
   * **`F_bridge_stitch`**: `slots_e1` + `pareto_u` + `val_bridge` + *Stitch* con `strict_u` (`20` semillas nuevas).

> **Ahorro masivo de cómputo:** Gracias a la invariancia de $U$, de los 4 brazos (`80` campañas) **38 campañas ya están calculadas en `F.0-AH`**. Solo hay que ejecutar **`42` campañas nuevas** (`2` de `H_capped` + `20` de `F_bridge` + `20` de `F_bridge_stitch`) para cerrar toda la Fase 1.

### Puerta Ágil Gate 1
* `F_bridge` (o `F_bridge_stitch`) elimina la penalización de `+24,96 %` en `transfer_U_G20` que sufría `H`, quedando en no-inferioridad frente a `A_capped` (pérdida $\le 1$ tarea sobre `120` y $\Delta \text{transfer\_U\_G20} \le +5\%$), con `0` regresiones por compresión y auditoría fría en `3` semillas sin fallos $\implies$ **GO inmediato a Sprint 2**.

---

## 3. Sprint 2 — Fase 2 Esencial: Memoria Contextual y 2.º Orden Real

Sin crear arquitecturas barrocas, atacar directamente los tres frenos que impedían mejoras de segundo orden en `E.1`:

1. **Memoria Retenida vs. Activa (`contextual_memory.py` ligero sobre `stitch.py`):**
   * Conservar en `retained_items` las macros certificadas sin inyectarlas a ciegas en toda tarea.
   * Seleccionar por episodio hasta $k_{\text{act}} \le 2$ macros visibles (`ActiveLibrary`) puntuadas por la ranura evolucionable `library` sobre rasgos observables de la tarea, manteniendo `executable_dependency_closure` para ejecutar macros anidadas sin aumentar el factor de ramificación.
2. **Ruptura del Techo de Profundidad 1 (`mabs_k` desbloqueado):**
   * Permitir composiciones de **profundidad `2`** en mutaciones dirigidas sobre las ranuras del `incumbent` (dentro de la misma cuota de `24` candidatos de `DiverseFrontier`) y permitir que `stitch.py` extraiga subárboles compartidos entre ranuras/políticas del archivo para crear `mabs_k`.
3. **Fin de los *Fixtures* Sintéticos en Meta-Evaluación (`meta_search.py`):**
   * Sustituir `_calibration_library_fixtures` y `_calibration_hindsight_fixtures` en promoción por un **micro-ensayo real de productividad**: partiendo de una instantánea resolutora `S`, el mecanismo candidato `M'` y el incumbente `M` disponen del mismo subpresupuesto $U_{\text{assay}}$ en `dev` y se comparan por el rendimiento en $U$ y consistencia del resolutor producido sobre `val_bridge`.
4. **Validación por Trasplante (`AA`, `EA`, `AE`, `EE`):**
   * Ejecutar `G2_contextual` sobre `60332–60351` (misma envolvente `72 B U`) y correr `diagnostics/transplant.py` comparando `AE` vs. `AA` y `EE` vs. `EA` a igual presupuesto $U$.

---

## 4. Sprint 3 — Fase 2.5: Someter a Veredicto la Cadena $M_0 \to M_1 \to M_2 \to M_3$

Este es el experimento que justifica todo el proyecto y al que debemos llegar sin desvíos:

1. **Protocolo de Cadena Metacognitiva (`diagnostics/run_meta_chain.py`):**
   * Dividir el banco de desarrollo/puente de cada semilla en **3 etapas disjuntas de experiencia** ($E_1, E_2, E_3$) y un banco externo congelado de evaluación de mecanismos ($B_{\text{eval}}$), usando si es necesario anchuras $w \in \{4, 5\}$ previamente verificadas en identificabilidad (`solved / consistent >= 0.70` en sintetizador exacto) para evitar el suelo degenerado de $w=3$.
   * **Eslabón 1 ($M_0 \to M_1$):** El mecanismo ancestral $M_0$ opera sobre $E_1$ con presupuesto $U_{\text{step}}$ y produce el mecanismo aprendido $M_1$ (política meta + `mabs_k` + selector contextual).
   * **Eslabón 2 ($M_1 \to M_2$):** $M_1$ dirige su propia búsqueda y selección sobre $E_2$ con idéntico presupuesto $U_{\text{step}}$ para producir $M_2$ *(en paralelo, control causal: $M_0$ corre sobre $E_2$ con idéntico $U_{\text{step}}$ produciendo $M_2^{\text{ctrl}}$)*.
   * **Eslabón 3 ($M_2 \to M_3$):** $M_2$ dirige la búsqueda sobre $E_3$ con presupuesto $U_{\text{step}}$ para producir $M_3$ *(control causal: $M_1$ y $M_0$ corren sobre $E_3$ con idéntico $U_{\text{step}}$)*.
2. **Medición de Productividad Pura $\Pi(M_k)$:**
   * Cada mecanismo congelado $M_k \in \{M_0, M_1, M_2, M_3\}$ recibe una **misma instantánea resolutora virgen $S_0$** y un mismo presupuesto de aprendizaje $U_{\text{eval}}$ sobre tareas nuevas, midiendo la cobertura y el coste $U$ del resolutor resultante en $B_{\text{eval}}$.
3. **Lectura Científica Directa (Sin Ambigüedad):**
   * **Si $\Pi(M_3) > \Pi(M_2) > \Pi(M_1) > \Pi(M_0)$ superando el SESOI y batiendo a los controles $M^{\text{ctrl}}$:** Se pasa inmediatamente a sellar y correr las `20` semillas confirmatorias vírgenes (`70001–70020`, Fase 4). Tendrás una demostración limpia y determinista de recursividad metacognitiva acotada.
   * **Si la cadena satura en $M_1$ o $M_2$:** Sabremos en cuestión de días —no de meses— que el cuello de botella real es la **expresividad representacional** (las 6 ranuras y 12 rasgos fijos), habilitando de inmediato abrir observadores sintetizables (`feature_synthesis`) o un dominio más rico sin haber desperdiciado un solo ciclo más en metrología de CPU.

---

## 5. Checklist de Acción Inmediata (Próximas 24–48 h de trabajo)

1. [ ] Sellar `U = 576·vm_steps + 373·obs_ops + 635·qf_lia_ops` como **Unidad Abstracta Independiente de Hardware** (dando por cerrado `1.A` sin recalibrar pesos).
2. [ ] Implementar `u_budget` transaccional + `pareto_u` + `val_bridge` + `strict_u` (Sprint 1).
3. [ ] Verificar por script que las `20` campañas `A` y `18` de las `20` campañas `H` de `F.0-AH` cumplen ya los techos `6,5 B / 72 B U`, reejecutando solo `H/60342` y `H/60349` bajo techo.
4. [ ] Lanzar las `40` campañas nuevas (`20` `F_bridge` + `20` `F_bridge_stitch`) repartiendo libremente lotes de semillas entre la nube y el sistema local.
5. [ ] Evaluar Gate 1 y saltar directamente a Sprint 2 / Sprint 3 ($M_0 \to M_3$).