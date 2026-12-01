#!/usr/bin/env python3
"""Generate execution appendix from actual logs and verified results, not estimates."""
import json,re,statistics,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
L=ROOT/'logs/escape_validation';P=ROOT/'logs/escape_population'
BASE=Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'INFORME_F_ESCAPE_base.md'
OUTPUT=Path(sys.argv[2]) if len(sys.argv)>2 else ROOT/'INFORME_F_ESCAPE.md'
def j(p,default=None):return json.loads(p.read_text()) if p.exists() else default
def txt(p,default='pendiente'):return p.read_text().strip() if p.exists() else default
def fmt(v):return f'{v:,}'.replace(',','.') if isinstance(v,int) else str(v)
def pct(v):return f'{100*v:+.2f} %'.replace('.',',')
lines=[BASE.read_text().rstrip(),'','## 10. Cierre de la validación definitiva','', '| Suite | Esperadas | Ejecutadas | Código de salida | Resultado | Tiempo (s) |','|---|---:|---:|---:|---|---:|']
validated=0
for name,count in [('regression',122),('F0',8),('F1',11),('checkpoints',5),('F_escape',10)]:
    log=txt(L/(name+'.log'),'');rc=txt(L/(name+'.exit'));m=re.search(r'Ran\s+(\d+)\s+tests?\s+in\s+([\d.]+)s',log);n=int(m.group(1)) if m else 0;ok=bool(m and n==count and rc=='0' and re.search(r'^OK\s*$',log,re.M));validated+=n if ok else 0
    lines.append(f'| `{name}` | {count} | {n} | {rc} | {"OK" if ok else "no validada"} | {m.group(2) if m else "—"} |')
lines+=['',f'**Total definitivo: {validated}/156.** Los logs y códigos de salida se conservan en `logs/escape_validation/`. La ejecución preliminar 10/10 no sustituye a la sesión definitiva.','']
if validated==156:
    lines+=['- Paridad off de las dos primeras generaciones 60332: digest semántico de prefijo `3797746f9ff4e1da960f22849e09d8e1015b832fa2b20d3c7cb38de6553d81e5`; SHA lógico `eceee98b9b1e652c221ad1662a236221ca4428c84d13414886c8d5b9a99c757d`.','- Invariancia conjunta a etiquetas ocultas y semillas de hash 1/2: SHA lógico `d3114a180466ba85e1185bc1911409323f7c5e214e1618f702ab51ba152ced68`.','- La campaña corta reanudada desde procesos independientes con hashseeds diferentes produjo memoria de rotación con 0, 1 y 2 firmas; el estado lógico y digest final coincidieron con la ejecución continua. Se verificaron ambos sentidos de incompatibilidad entre diarios `off` y activos.','- Se rechazaron exactamente 60344/G14 y 60351/G12 en el test retrospectivo; los otros diez casos pasaron.','- Se forzó un rechazo en dev, verificando el cortocircuito y la identidad de U, y un `BudgetExhausted` a mitad del puente, verificando que el parcial no llega al selector ni a la memoria de intentos.','']
e=j(L/'real_boundary_60339_G4_final.json')
if e:
    t=e['record']['meta_search']['escape_telemetry'];lines+=['### 10.1 Frontera real aislada de validación (no población)','',f"En 60339/G4 se detectaron {t['pool_detected_count']} eventos elegibles y se retuvieron {t['pool_unique_count']} firmas únicas. La plaza fue {t['plan_position']} (base cero). El candidato de escape superó el predicado de tres bancos, pero no ganó la selección; el ganador ordinario no fue desplazado artificialmente. U del candidato: {fmt(t['u_spent_escape'])}; referencia puente compartida: {fmt(t['shared_bridge_ref_U'])}; delta agregado: {fmt(t['u_deltas']['total'])} U. U de aprendizaje de la transición: {fmt(e['record']['learning_cost']['U'])}. El registro completo se incluye como evidencia.",'']
s=j(ROOT/'analysis_F_escape/summary.json',{});a=s.get('aggregate',{});rows=s.get('complete',[]);full=s.get('full_arm_evaluable',False);n=len(rows);partial=j(P/'prefixes_verified.json',[])
lines+=['## 11. Ejecución poblacional','',f'Código de salida del proceso poblacional: `{txt(P/"run.exit")}`. Campañas finales publicadas y verificadas: **{n}/20**. Transiciones finales publicadas: {sum(x["generations"] for x in rows)}/400. Prefijos parciales verificados: {len(partial)} ({sum(x["generations"] for x in partial)} transiciones).','',f'Matriz de controles históricos: A 20/20, H 20/20, F_bridge 20/20. F_escape {n}/20. No se mezcla ningún prefijo parcial con G20; no se ha ejecutado F_bridge_stitch ni F_escape_stitch.','']
if not full:lines+=['**Gate 1 no evaluable por población incompleta.** Los agregados siguientes, si existen, son exclusivamente del subconjunto publicado; no son estimaciones de G20 sobre las veinte semillas.','']
if rows:
    lines+=['### 11.1 Comparación pareada sobre el subconjunto completo','', '| Indicador | A | H | F_bridge | F_escape |','|---|---:|---:|---:|---:|']
    for k,label in [('transfer_solved','Transfer resueltas'),('transfer_U','Transfer U'),('held_solved','Held resueltas'),('held_U','Held U'),('learning_U','Aprendizaje U')]:
        refs=[s['paired'][arm]['reference'][k] for arm in ('A_capped','H_capped','F_bridge')];lines.append('| '+label+' | '+' | '.join(fmt(v) for v in refs+[a[k]])+' |')
    lines+=['','| Comparación | Delta agregado U transfer | Mediana de ratio pareado | Menor / igual / mayor U |','|---|---:|---:|---:|']
    for arm in ('A_capped','H_capped','F_bridge'):
        p=s['paired'][arm];lines.append(f"| F_escape vs {arm} | {pct(p['transfer_U_ratio']-1)} | {p['median_transfer_U_ratio']:.6f} | {p['transfer_U_lower']} / {p['transfer_U_equal']} / {p['transfer_U_higher']} |")
    lines+=['','### 11.2 Resultados por semilla','', '| Semilla | Transfer res. | Transfer U | Delta U frente a A | Delta U frente a F_bridge | Aprendizaje U | Escape eval. | Escape promos. | Pico |','|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    pa={x['seed']:x for x in s['paired']['A_capped']['pairs']};pf={x['seed']:x for x in s['paired']['F_bridge']['pairs']}
    for r in rows:
        seed=r['seed'];lines.append(f"| {seed} | {r['transfer_solved']}/6 | {fmt(r['transfer_U'])} | {fmt(pa[seed]['transfer_U_delta'])} | {fmt(pf[seed]['transfer_U_delta'])} | {fmt(r['learning_U'])} | {r['escape_completed']} | {r['escape_promotions']} | {r['peak_transfer']} |")
    lines+=['','### 11.3 Diagnóstico de acceso, presupuesto y generalización','', '| Indicador | Resultado |','|---|---:|']
    for k,label in [('recorded_generations','Transiciones con registro'),('null_transitions','Transiciones nulas'),('budget_denials','Transiciones con denegación de U'),('evaluated_candidates','Candidatos completamente evaluados'),('escape_pool_detected','Eventos elegibles antes de deduplicación'),('escape_pool_unique','Entradas retenidas (suma por generación)'),('escape_pool_cap_hits','Generaciones con pool de 512'),('escape_scheduled','Plazas escape programadas'),('escape_completed','Evaluaciones escape terminales'),('escape_accepted','Admisiones escape'),('escape_rejected','Rechazos escape'),('escape_truncated','Truncamientos escape'),('escape_budget_before_start','Inanición antes de empezar'),('escape_budget_during','Inanición durante evaluación'),('escape_promotions','Promociones escape'),('escape_candidate_U','U total de evaluación escape'),('escape_shared_ref_U','U referencias compartidas iniciadas por escape'),('escape_no_promotion_U','U candidato sin promoción directa'),('escape_promoted_U','U candidatos promovidos'),('escape_promotions_local_U_increase','Promociones escape con aumento local dev/val'),('escape_promotions_transfer_U_increase','Promociones escape con aumento transfer U frente a estado previo'),('escape_promotions_transfer_solved_loss','Promociones escape con pérdida transfer resueltas frente a estado previo'),('regressive_compression','Regresiones por compresión ordinaria'),('hard_commit_failures','Fallos de cierre'),('costchecks','Identidades aritméticas U comprobadas')]:
        lines.append(f'| {label} | {fmt(a.get(k,0))} |')
    lines+=['','El coste sin promoción directa no implica necesariamente ausencia de información o de efecto posterior; es una medida de gasto sin retorno inmediato por esa ruta. Las variaciones ex post de transferencia tras una promoción son diagnósticas, no recompensas ni una prueba causal aislada.','', 'Motivos de escape (conteo por generación con registro):','']
    for k,v in sorted(s['escape_reasons'].items(),key=lambda x:(-x[1],x[0])):lines.append(f'- `{k}`: {v}.')
    lines+=['', 'Estados de transición: '+', '.join(f'`{k}`={v}' for k,v in s['transition_statuses'].items())+'.','']
    if a.get('escape_scheduled',0):lines+=['',f"Fracción de plazas terminales: {a['escape_completed']/a['escape_scheduled']:.2%}; fracción admitida entre terminales: {a['escape_accepted']/a['escape_completed']:.2%}"+ (f"; fracción de admitidas que ganó: {a['escape_promotions']/a['escape_accepted']:.2%}." if a['escape_accepted'] else '.') if a['escape_completed'] else 'Ninguna plaza alcanzó veredicto terminal.','']
if partial:
    lines+=['### 11.4 Prefijos persistidos (no incluidos en G20)','', '| Semilla | Transiciones | U aprendizaje | Fallos de cierre | Identidades de coste |','|---:|---:|---:|---:|---:|']
    for r in partial:lines.append(f"| {r['seed']} | {r['generations']} | {fmt(r['learning_U'])} | {r['hard_commit_failures']} | {r['cost_identities']} |")
    lines+=['']
lines+=['## 12. Dictamen Gate 1','']
if full:
    g=s['quantitative_gates'];lines+=['| Indicador | Umbral | Observado | Resultado |','|---|---:|---:|---|']
    for k,name,threshold,v in [('transfer_solved','Transfer resueltas','≥83/120',a['transfer_solved']),('transfer_U','Transfer U','≤11.239.388.593',a['transfer_U']),('regressive_compression','Regresiones compresión','0',a['regressive_compression']),('hard_commit_failures','Fallos de cierre','0',a['hard_commit_failures']),('peak_regressed','Deriva pico→G20','<5/20',a['peak_regressed'])]:lines.append(f'| {name} | {threshold} | {fmt(v)} | {"PASA" if g[k] else "FALLA"} |')
    lines+=['']
    cold=j(P/'cold_audit.json')
    if cold:
        lines+=['### 12.1 Auditoría fría','', '| Semilla | Resultado | Generaciones | Chequeos semánticos | Identidades U |','|---:|---|---:|---:|---:|']
        for r in cold:lines.append(f"| {r['seed']} | {'PASA' if r.get('passed') else 'FALLA'} | {r.get('generations','—')} | {r.get('semantic_checks','—')} | {r.get('cost_identities','—')} |")
        lines+=['']
    if not all(g.values()):lines+=['**NO-GO cuantitativo.** No se ejecuta auditoría fría ni variante con Stitch. Sprint 2 bloqueado.','']
    elif cold and len(cold)==3 and all(r.get('passed') for r in cold):lines+=['**GO de Gate 1 conforme a la especificación cuantitativa y auditoría fría.** El brazo con Stitch no se ejecutó; su integración o evaluación queda como decisión explícita, separada de esta corrida. No se ha implementado Sprint 2.','']
    else:lines+=['**Requisitos cuantitativos superados, Gate 1 pendiente de auditoría fría completa.** No se abre Sprint 2 hasta cerrar el requisito de tres semillas (al menos dos con promoción de escape).','']
else:lines+=['**Gate 1 pendiente, Sprint 2 bloqueado.** No se interpreta una población incompleta como evidencia de fracaso ni de éxito.','']
lines+=['## 13. Reproducibilidad y límites','', 'El paquete contiene todos los fuentes, diff exacto, especificación y revisión, manifiestos, logs, resultados históricos conservados, resultados nuevos realmente publicados, diarios parciales si existen, análisis por semilla y script de auditoría. Los 38 controles históricos referenciados requieren el ZIP AH anterior para auditar sus trazas completas. No se han utilizado reservas piloto o confirmatorias. Los resultados son diagnósticos; aun un Gate 1 favorable no demuestra una cadena autónoma M0→M3.','', 'Comandos: `bash diagnostics/validate_F_escape.sh`, `bash diagnostics/launch_F_escape.sh`, `python3 -B diagnostics/analyze_F_escape.py`, y, si procede, `python3 -B diagnostics/audit_capped.py results_F_escape/F_escape/<seed>/campaign.json.gz`. Consultar `README_F_ESCAPE.md`.','']
OUTPUT.write_text('\n'.join(lines),encoding='utf-8')
