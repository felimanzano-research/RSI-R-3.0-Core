# Protocolo de Actuación Detallado v2.0: `RSI-R-3.0-Core`

**Versión:** 2.0 (Protocolo Rector) · 30 de noviembre de 2026

**Línea base congelada:** `RSI-R-2.2-E.1` ($N = 20$ semillas `60332–60351`, `122/122` pruebas históricas en verde)

**Alcance arquitectónico:** Este protocolo define y valida **`RSI-R-3.0-Core`** (sustrato formal, memoria contextual amortizada, escalado identificable y prueba de recursividad metacognitiva $M_0 \to M_1 \to M_2 \to M_3$). La internalización completa de la función diagnóstica y experimental (hipótesis causales autónomas, gemelos ecológicos y orquestación libre) se reserva para **`RSI-R-3.0-Mirror` / `RSI-R-4.0`**, condicionada a la superación de `Core`.

## 0. Principios Operativos y Contabilidad Calibrada (No Negociables)

1. **Una intervención por hito:** Nunca mezclar en la misma comparación cambios de frontera (`E.1`), cambios de compuerta (`F`) y cambios de memoria o meta-evaluación (`G`) sin brazos intermedios pareados.

2. **Higiene estricta de semillas:** Las semillas `60332–60351` quedan permanentemente designadas como **lote de desarrollo y diagnóstico**. Cualquier ajuste de código o umbral tras observar un resultado invalida ese lote como confirmatorio.

3. **Contabilidad separada y unidad lógica calibrada (**$U$**):** No se suman magnitudes heterogéneas (expansiones, pasos VM y segundos de CPU). Se mantienen contadores separados para auditoría (`obj_exp`, `meta_exp`, `vm_steps`, `obs_ops`, `qf_lia_ops`, `cpu_s`, `rss_mb`) y se fija una única **unidad lógica calibrada y versionada** para igualar presupuestos de forma determinista:
   

   $$
   U = \alpha_1 \cdot \text{vm\_steps} + \alpha_2 \cdot \text{obs\_ops} + \alpha_3 \cdot \text{qf\_lia\_ops}
   $$

   
   donde los pesos $(\alpha_1, \alpha_2, \alpha_3)$ se calibran mediante regresión lineal contra `cpu_ns` sobre una máquina de referencia antes de iniciar la Fase 1 y quedan congelados en el manifiesto de versión.

4. **Cero contaminación de *holdouts*:** Ninguna decisión de promoción, ajuste de hiperparámetros ni selección de arquitectura puede consultar `held_final`, `transfer_final` ni `far_transfer_final`.

5. **Relevancia arquitectónica (SESOI) además de significación estadística:** Un valor $p < 0.05$ no basta por sí solo. Toda afirmación confirmatoria exige superar conjuntamente significación estadística y un **tamaño mínimo de efecto relevante (SESOI)** predeclarado.

## 1. Mapa Maestro de Fases y Puertas (*Go / No-Go*)

| Fase | Nombre | Lote de semillas | Objetivo central | Puerta de salida (*Go / No-Go*) | 
| ----- | ----- | ----- | ----- | ----- | 
| **Fase 0** | Cierre causal acotado de `E.1` | `60332–60351` (diagnóstico) | Identificar los efectos exactos de `no_stitch`, `split` y el paquete conjunto `(ops + quota)` | Matriz causal documentada con alcance explícito + auditorías frías `0` fallos | 
| **Fase 1** | `R-2.2-F`: Compuertas y anti-inversión de escala | `60332–60351` (diagnóstico) | Corregir `ast_compression_gain`, mitigar inversión $w=3 \to w=4$ e implantar unidad $U$ | **Estabilidad + no-inferioridad** frente a `A_R21_no_stitch` en `transfer` ($w=4$) sin inversión de escala | 
| **Fase 2** | `R-2.2-G`: Memoria contextual y 2.º orden real | `60332–60351` (diagnóstico) | Separar biblioteca retenida vs. activa, desbloquear `mabs_k` y validar mediante trasplantes `AA/EA/AE/EE` | Ahorro neto amortizado positivo + ventaja en trasplante (`AE > AA` o `EE > EA`) a igual $U$ | 
| **Fase 2.5** | **Prueba de cadena metacognitiva** | `60332–60351` (diagnóstico) | Verificar transiciones sucesivas $M_0 \to M_1 \to M_2 \to M_3$ con ablación causal del mecanismo previo | $k \ge 2$ transiciones causales consecutivas (RSI acotada) / $k \ge 3$ (multigeneracional) | 
| **Fase 3** | Escalado identificable e infraestructura | Piloto `65001–65005` | Validar identificabilidad en $w \in \{4, 5, 6\}$, `trace_store` deduplicado y coordenadas exactas | Tasa de identificabilidad por encima del umbral + reducción disco/RAM $\ge 80\%$ | 
| **Fase 4** | Campaña confirmatoria pre-registrada | **`70001–70020`** (inéditas) | Evaluación ciega bajo contraste primario único + SESOI + auditoría fría del `100 %` | Clasificación en 5 niveles de evidencia + artefacto sellado SHA-256 | 

## 2. Fase 0: Congelación y Cierre Causal Acotado de `E.1`

**Objetivo:** Completar el subconjunto mínimo de brazos de `E.1` declarando con precisión qué efectos quedan identificados y cuáles requieren ejecuciones adicionales.

### Paso 0.1 — Verificación de integridad de la línea base

Ejecutar desde la raíz de `RSI_R_2_2_E1_entregable`:

```
sha256sum -c SHA256SUMS.txt
python3 -B diagnostics/test_E1.py

```

Confirmar `7/7` pruebas dirigidas en verde y `0` discrepancias de hash.

### Paso 0.2 — Ejecución del subconjunto causal mínimo (`36` campañas)

1. **`H_E1_no_stitch` (`20` semillas, `60332–60351`):** Aísla el efecto residual de las primitivas `abs_k` en `G_E1`.

2. **`D_split` (`16` semillas pendientes, `60336–60351`):** Aísla el efecto de neutralizar la poda meta frente a `E`.

```
python3 -B run_population.py \
  --out results_E1 \
  --variants H_E1_no_stitch D_split \
  --generations 20 \
  --workers 4

```

### Paso 0.3 — Declaración explícita del alcance causal identificado

* `G_E1 − H_E1_no_stitch` identifica el **efecto residual de *Stitch*** bajo `E.1`.

* `D_split − E` identifica el **efecto de separar la poda meta (`split`)**.

* `G_E1 − D_split` identifica únicamente el **efecto conjunto de `(ops + quota + su interacción)`**; no separa `ops` de `quota` individualmente.

* *Decisión condicional:* Ejecutar `E_ops` y `F_quota` solo si `|G_E1 − D_split| > 10%` en expansiones de `transfer` o en frecuencia de promociones de `prune`.

### Paso 0.4 — Auditoría semántica fría y consolidación

```
for s in 60336 60340 60348; do
  python3 -B diagnostics/audit_one.py results_E1/G_E1/${s}/campaign.json.gz
done
for s in 60332 60338 60340; do
  python3 -B diagnostics/audit_one.py results_E1/H_E1_no_stitch/${s}/campaign.json.gz
done
python3 -B diagnostics/population_E1_report.py

```

### Puerta de salida (Gate 0)

* \[ \] `H_E1_no_stitch` (`20/20`) y `D_split` (`20/20`) completados e íntegros.

* \[ \] Auditorías semánticas muestrales con `0` fallos.

* \[ \] Informe de atribución causal con separación explícita entre efectos identificados individualmente y efectos compuestos `(ops + quota)`.

## 3. Fase 1: `R-2.2-F` — Compuertas de Productividad, Anti-Inversión y Unidad $U$

**Objetivo:** Corregir los modos de fallo demostrados en `R-2.1` y `G_E1` sin exigir todavía que la arquitectura sin memoria contextual supere a `no_stitch`.

### Paso 1.1 — Calibración de la unidad lógica $U$ y contabilidad jerárquica (`policy.py`, `search.py`)

1. Corregir el reinicio silencioso de *fuel* en `Scheduler._eval` para que toda invocación descuente de un presupuesto padre común por generación.

2. Registrar por separado `obj_exp`, `meta_exp`, `vm_steps`, `obs_ops`, `qf_lia_ops`, `cpu_s` y `rss_mb`.

3. Calibrar los pesos $(\alpha_1, \alpha_2, \alpha_3)$ de $U$ mediante regresión contra `cpu_ns` sobre la máquina de referencia y congelarlos en la configuración de versión.

### Paso 1.2 — Criterio de Pareto en `tasks.py::paired_obs_comparison`

1. Eliminar la promoción lexicográfica incondicional por `ast_compression_gain` y `dag_parsimony_gain` cuando aumentan el coste.

2. Exigir `delta_U <= 0` (y `delta_expansions <= 0`) para aceptar cualquier promoción basada en compresión AST o parsimonia DAG.

3. Conservar el comparador histórico únicamente detrás de `legacy_gate=True`.

### Paso 1.3 — Mitigación de la inversión de escala $w=3 \to w=4$ (distinguiendo corrección de heurística)

Separar explícitamente **invariantes de corrección semántica** (nunca descartar definitivamente un nodo no refutado, garantizado por la cola diferida) de **sesgos heurísticos de productividad**:

1. **Mecanismo primario — `F_bridge` (validación puente en** $w+1$**):** Incorporar un banco de selección `val_bridge` de anchura $w+1$ (estrictamente disjunto de `transfer_final` en tabla de verdad, semilla e IDs) y exigir no-regresión en cobertura y coste $U$ antes de promover una política objeto.

2. **Hipótesis de regularización ablatable — `F_dom` (`qf_lia.py` / `dominance.py`):** Evaluar en ablación una restricción heurística sobre $\mathcal{P}_{\text{obs}}$ que penalice o bloquee el diferimiento sistemático en nodos iniciales (`refuted == 0`, `depth <= 2`, `matched == 0`). Etiquetarla explícitamente como **regularización heurística**, nunca como teorema universal de validez, dado que la poda temprana puede ser beneficiosa en ciertos contextos.

### Paso 1.4 — Endurecimiento de la guardia de *Stitch* (`rsi.py::check_library_val_guard`)

1. Eliminar el pasillo permisivo `val_non_regressing` (que admitía primitivas con `d_comp == 0` y `d_exp >= 0`).

2. Exigir ganancia estricta en `val_near` con techo duro de sobrecoste (`delta_U <= 0.10 * ref_U`) y no-regresión en `val_bridge`.

### Paso 1.5 — Validación A/B de Fase 1

1. Ejecutar regresión completa (`122` tests históricos + pruebas nuevas de conservación de $U$, no-regresión de compresión y aislamiento de `val_bridge`).

2. Correr `F_bridge`, `F_dom` y `F_both` sobre las `20` semillas de diagnóstico (`60332–60351`) en `results_F/` a presupuesto calibrado $U$ equivalente.

### Puerta de salida (Gate 1 — Estabilidad y no-inferioridad)

* \[ \] `100 %` de la suite de regresión + pruebas nuevas en verde.

* \[ \] `0` promociones regresivas por `ast_compression_gain` y deriva Pico $\to$ G20 inferior al `$25\%$` de semillas.

* \[ \] **Desaparición de la inversión de escala y no-inferioridad:** la variante ganadora elimina el deterioro en $w=4$ y alcanza **no-inferioridad** frente a `A_R21_no_stitch` en `transfer` ($w=4$) (margen de no-inferioridad predeclarado: pérdida $\le 1$ tarea en `120` y sobrecoste en $U \le 5\%$). *Nota: no se exige todavía superar a `no_stitch` para desbloquear la Fase 2, ya que la memoria contextual puede ser precisamente la capacidad necesaria para lograrlo.*

## 4. Fase 2: `R-2.2-G` — Memoria Contextual y Productividad de 2.º Orden

**Objetivo:** Demostrar ganancia neta amortizada en la adquisición de conocimiento (`abs_k` y `mabs_k`) y superioridad causal de mecanismos aprendidos mediante trasplantes.

### Paso 2.1 — Memoria retenida vs. biblioteca activa (`contextual_memory.py`, `stitch.py`)

1. Dividir `DualLibrary` en:

   * `retained_items`: catálogo de primitivas certificadas con su coste de descubrimiento $D$ y evidencia histórica.

   * `ActiveLibrary`: producciones visibles seleccionadas por episodio (`visible_productions`) junto con el cierre ejecutable de dependencias (`executable_dependency_closure`) para invocar macros compuestas sin inflar la ramificación.

2. Instrumentar `phase_law.py` midiendo el ahorro neto amortizado en unidades $U$:
   

   $$
   \text{ahorro\_neto}_U(N) = N\big[\rho B_c - (1 - \rho)A_c\big] - D - M
   $$

   
   informando por separado $D$ (descubrimiento/certificación), $M$ (mantenimiento/activación), $B_c$ (ahorro en beneficiadas), $A_c$ (sobrecoste en perjudicadas) y tasa de éxito.

### Paso 2.2 — Desbloqueo estructural de `mabs_k`

1. Permitir composiciones anidadas de profundidad `2` dentro de ranuras ganadoras (`mutation_depth = 2` acotado por cuota o cruce estructural entre políticas del archivo).

2. Revisar `stitch.py::policy_components_corpus` para extraer subárboles reutilizados en múltiples ranuras/políticas sin bloqueo por deduplicación exacta de componentes completos, validando cada `mabs_k` por productividad fuera de muestra.

### Paso 2.3 — Sustitución de *fixtures* por ensayos contrafactuales (`meta_search.py`)

1. Relegar `_calibration_library_fixtures` y `_calibration_hindsight_fixtures` exclusivamente a pruebas unitarias.

2. Evaluar cambios en ranuras meta (`library`, `hindsight`, `meta_queue`) partiendo de una instantánea resolutora congelada `S`: ejecutar el mecanismo incumbente `M` y el candidato `M'` a idéntico presupuesto $U$ y medir el resolutor resultante en `val_bridge`.

### Paso 2.4 — Matriz de trasplantes causales (`diagnostics/transplant.py`)

Ejecutar los cuatro brazos pareados a coste calibrado $U$ equivalente:

* **`AA`**: Resolutor ancestral + mecanismo ancestral (línea base).

* **`EA`**: Resolutor evolucionado + mecanismo ancestral (valor del resolutor heredado).

* **`AE`**: Resolutor ancestral + mecanismo evolucionado (**valor causal del mecanismo adquirido:** `AE − AA`).

* **`EE`**: Resolutor evolucionado + mecanismo evolucionado (**interacción:** `EE − EA`).

### Puerta de salida (Gate 2)

* \[ \] La memoria contextual supera tanto a la admisión global (`R-2.1`) como a `A_R21_no_stitch` en ahorro neto amortizado en `transfer`.

* \[ \] Al menos un mecanismo adquirido de segundo orden demuestra ventaja en trasplante (`AE > AA` o `EE > EA`) a presupuesto calibrado $U$ equivalente.

## 5. Fase 2.5: Prueba de Generaciones Metacognitivas Sucesivas ($M_0 \to M_1 \to M_2 \to M_3$)

**Objetivo:** Superar el límite del meta-aprendizaje de «disparo único» ($M_0 \to M_1$) y evaluar si el sistema exhibe **recursividad productiva real**: que un mecanismo adquirido $M_k$ produzca un mecanismo posterior $M_{k+1}$ todavía más productivo fuera de muestra.

### Paso 2.5.1 — Definición de la cadena de transiciones

Partiendo del mecanismo ancestral $M_0$, ejecutar una cadena controlada de descubrimiento y validación de mecanismos:

$$
M_0 \xrightarrow{\text{descubrimiento + validación}} M_1 \xrightarrow{M_1\text{ busca su mejora}} M_2 \xrightarrow{M_2\text{ busca su mejora}} M_3
$$

### Paso 2.5.2 — Doble prueba obligatoria por transición ($M_k \to M_{k+1}$)

Para que una transición $M_k \to M_{k+1}$ cuente como paso recursivo válido, debe superar dos comprobaciones independientes sobre bancos disjuntos y a igual presupuesto calibrado $U$:

1. **Mejora de productividad metacognitiva fuera de muestra:**
   

   $$
   \Pi(M_{k+1}) > \Pi(M_k) + \Delta_{\text{SESOI}}
   $$

   
   donde $\Pi(M)$ mide la ganancia generalizable producida por $M$ al entrenar desde una instantánea resolutora común $S$ y evaluar en `val_bridge` / reserva independiente a igual presupuesto $U$.

2. **Ablación causal del mecanismo previo:** Demostrar que usar $M_k$ como motor de búsqueda para descubrir $M_{k+1}$ alcanza mayor productividad o menor coste $U$ que intentar descubrir un mecanismo equivalente partiendo directamente desde $M_0$ (o $M_{k-1}$) bajo el mismo presupuesto $U$.

### Puerta de salida (Gate 2.5 — Criterio graduado de RSI)

* \[ \] **Nivel A — Recursividad productiva acotada (**$k \ge 2$**):** Al menos **dos transiciones causales consecutivas** ($M_0 \to M_1 \to M_2$) verificadas en semillas independientes.

* \[ \] **Nivel B — Recursividad multigeneracional sostenida (**$k \ge 3$**):** Tres o más transiciones causales consecutivas ($M_0 \to M_1 \to M_2 \to M_3$).

* *Registro de saturación:* Si la cadena satura en $M_1$ o $M_2$, documentar exactamente qué cuello expresivo o presupuestario detuvo la recursividad antes de avanzar a Fase 3.

## 6. Fase 3: Escalado Identificable e Infraestructura

**Objetivo:** Garantizar que el escalado a $w \in \{4, 5, 6\}$ reduce realmente la subdeterminación inductiva y eliminar el cuello de disco/RAM antes de la campaña confirmatoria.

### Paso 3.1 — Almacén deduplicado de trazas (`trace_store.py`)

* Almacenar las trazas una sola vez por su hash criptográfico a nivel de campaña manteniendo auditoría fría al `100 %`.

* Objetivo técnico: reducir disco de `~360 MB` a `< 20 MB` por campaña y RAM pico `< 250 MB`.

### Paso 3.2 — Coordenadas adimensionales exactas (`core.py`, `reachability.py`)

* Reemplazar el redondeo flotante `round(1000.0 * count / active_count)` por aritmética entera exacta compatible con `qf_lia.py`.

* Exponer versiones normalizadas de `cost` y `nodes` calibradas a la anchura $w$ y al coste base de la gramática, preservando las magnitudes absolutas para auditoría.

### Paso 3.3 — Prueba previa de identificabilidad en $w \in \{4, 5, 6\}$

Dado que aumentar $w$ no garantiza automáticamente reducir la subdeterminación bajo `hybrid`, antes de correr campañas evolutivas se ejecuta un ensayo de identificabilidad por configuración `(w, profundidad, máscara, bank_size)`:

1. Medir sobre `exact_dag_synth` la brecha inductiva (`consistent - solved`) y la fracción de tareas con múltiples circuitos mínimos consistentes sobre las filas observadas.

2. Ajustar la proporción de filas observadas y las familias estructurales en `task_families.py` hasta superar el umbral mínimo de identificabilidad predeclarado (p. ej., `solved / consistent >= 0.70` en `exact_dag_synth`).

3. Separar `external_oracle.py` en proceso independiente para la evaluación de reservas finales.

### Paso 3.4 — Piloto de calibración (`65001–65005`)

Ejecutar un piloto de `5` semillas nuevas (`65001–65005`) en el régimen validado para calibrar presupuestos $U$, tiempo de CPU y potencia estadística ($1 - \beta \ge 0.80$).

### Puerta de salida (Gate 3)

* \[ \] Identificabilidad del banco verificada cuantitativamente por encima del umbral fijado.

* \[ \] Reducción de disco/RAM $\ge 80\%$ y `100 %` de pruebas + aislamiento de proceso en verde.

* \[ \] Piloto `65001–65005` completado con tamaño muestral confirmatorio $N$ determinado por análisis de potencia.

## 7. Fase 4: Campaña Confirmatoria Pre-registrada y Cierre Científico

**Objetivo:** Obtener evidencia confirmatoria ciega, auditable y publicable sobre semillas inéditas bajo un contraste primario único y SESOI predeclarados.

### Paso 4.1 — Congelación del protocolo (`EXPERIMENT_PROTOCOL.md` sellado por SHA-256)

Antes de ejecutar la primera semilla confirmatoria, fijar por escrito:

1. **Lote inédito de semillas:** `70001–70020` ($N = 20$ mínimo; ampliar a $N = 30$ si el piloto de Fase 3 indica potencia $< 0.80$).

2. **Contraste primario único:** Diferencia pareada en la **tasa de resolución `transfer_final` a presupuesto lógico calibrado** $U$ **fijo** entre `RSI-R-3.0-Core` completo y su control con mecanismo de aprendizaje congelado (`frozen_meta`).

3. **Tamaño mínimo de efecto relevante (SESOI) y tratamiento de empates/no resueltos:**

   * Las tareas no resueltas computan como `0` sin censura.

   * **SESOI primario:** ganancia $\ge +5\text{ puntos porcentuales}$ en tasa de resolución en `transfer_final` (o, en el contraste secundario jerárquico a igual resolución sobre pares mutuamente resueltos `common_solved`, reducción $\ge 15\%$ en coste lógico calibrado $U$).

   * **Empates:** incluidos explícitamente en el denominador de los estimadores de efecto (Hodges-Lehmann y correlación rango-biserial); inferencia mediante test pareado de permutación / Wilcoxon bilateral + IC 95 % por *bootstrap* sobre semillas (unidad experimental = semilla).

   * **Comparaciones secundarias** (vs. `A_no_stitch`, vs. `R-2.1`, cadena $M_k$): ajustadas mediante Holm-Bonferroni.

### Paso 4.2 — Ejecución ciega con reservas offline

1. Ejecutar la matriz confirmatoria (`R-2.1`, `A_no_stitch`, `R-2.2-F`, `RSI-R-3.0-Core`, `RSI-R-3.0-Core_frozen_meta`) sin acceder a `held_final`, `transfer_final` ni `far_transfer_final` durante la evolución.

2. Congelar todas las genealogías y emitir sus *digests* semánticos reproducibles.

3. Ejecutar `external_oracle.py` offline sobre las reservas finales junto con `HoldoutBaselineSuite` completo (`bottom_up_base`, `bottom_up_library`, `exact_dag_synth`, `classic_dnf`).

### Paso 4.3 — Auditoría integral del `100 %` y empaquetado

* Ejecutar auditoría semántica fría sobre **el `100 %` de las campañas confirmatorias**.

* Generar `SHA256SUMS.txt` con doble *digest* (semántico reproducible + integridad de archivo).

### Paso 4.4 — Clasificación final de evidencia (`RSI-R-3.0-Core`)

Informar explícitamente el nivel alcanzado sobre `70001–70020` sin reajustar parámetros:

1. **Infraestructura validada:** contratos, unidad $U$, aislamiento y auditoría al `100 %`.

2. **Autonomía representacional:** capacidades o memoria contextual con ahorro amortizado fuera de muestra.

3. **Mejora metacognitiva (2.º orden):** mecanismo adquirido superior a `frozen_meta` por encima del SESOI (`AE > AA` / `EE > EA`).

4. **Recursividad productiva acotada (**$k \ge 2$**):** cadena causal $M_0 \to M_1 \to M_2$ verificada fuera de muestra.

5. **Recursividad multigeneracional (**$k \ge 3$**):** cadena causal $M_0 \to M_1 \to M_2 \to M_3$ verificada; base habilitante para diseñar **`RSI-R-3.0-Mirror` / `RSI-R-4.0`** (cierre reflexivo completo).