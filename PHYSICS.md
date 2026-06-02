# Documentação Técnica - Física das Placas Tectônicas

## Modelagem Física

Este simulador implementa um modelo realista de dinâmica de placas tectônicas baseado em princípios de mecânica clássica e geofísica.

## 1. Propriedades das Placas

### Parâmetros Físicos

Cada placa é caracterizada por:

```
Centro (x, y): posição do baricentro da placa
Velocidade (vx, vy): km/ano (típico: 1-10 cm/ano na Terra)
Tamanho: raio da placa em km (50-150 km no simulador)
Espessura: 50-200 km (litosfera)
Densidade: 2.7-3.3 g/cm³
Rotação angular: -2 a 2 graus/ano
```

### Cálculo de Massa

A massa é calculada como:

$$M = \rho \cdot A \cdot h$$

Onde:
- **ρ**: densidade (g/cm³)
- **A**: área da placa (πr²)
- **h**: espessura (km)

Isto garante que placas maiores e mais densas têm mais influência nas colisões.

## 2. Dinâmica das Placas

### Equação de Movimento

Cada passo de simulação (dt):

```
x(t+dt) = x(t) + v(t) · dt
θ(t+dt) = θ(t) + ω(t) · dt
```

### Força de Arrasto Mantélico

O manto exerce uma força de fricção real:

$$F_{arrasto} = -αM\vec{v}$$

Onde α é o coeficiente de fricção. Isto causa desaceleração natural das placas.

A aceleração é:
$$a = F/M = -α·v$$

Logo:
$$v(t+dt) = v(t) · e^{-α·dt}$$

**Implementação**: `friction_coefficient = 0.02`, aplicado de forma estável com `exp(-α·dt)`.

### Rotação

A rotação angular também decresce:
$$ω(t+dt) = ω(t) · e^{-β·dt}$$

**Implementação**: `rotational_drag = 0.08`.

## 3. Detecção de Colisões

### Broad Phase

Usa distância entre centros como teste rápido. Como o mapa é toroidal, a distância é calculada pela menor imagem periódica:

$$d = ||placa_2.centro - placa_1.centro||$$

Condição para colisão:
$$d ≤ (r_1 + r_2) + threshold$$

Onde `threshold = 25 km` por padrão para antecipação suave do contato.

### Classificação de Colisão

Baseado na velocidade relativa e direção:

1. **Velocidade relativa normal** (perpendicular ao contato):
   $$v_n = (v_2 - v_1) · \hat{n}$$

2. **Velocidade relativa tangencial** (paralela ao contato):
   $$v_t = ||v_{rel} - v_n · \hat{n}||$$

**Tipos de colisão**:
- **CONVERGENTE**: $v_n < 0$ e a componente normal domina → placas se aproximam
- **DIVERGENTE**: $v_n > 0$ e a componente normal domina → placas se afastam
- **TRANSFORMANTE**: componente tangencial maior que a normal (`transform_ratio = 1.25`) ou normal dentro da zona morta (`normal_dead_zone = 0.005 km/ano`)

Essa escala é importante porque as velocidades do simulador ficam tipicamente entre `0.01` e `0.15 km/ano`; um limiar absoluto de `0.5 km/ano` classificaria praticamente todos os contatos como transformantes.

## 4. Resposta à Colisão

### Colisão Convergente

Simula subducção e colisão de continentes:

1. **Impulso normal inelástico**:
   a velocidade de fechamento é reduzida por um impulso proporcional à massa reduzida das placas.

2. **Fricção tangencial**:
   parte do escorregamento lateral é dissipada durante o contato.

3. **Espessamento crustal** (crustal thickening):
   o ganho de espessura é gradual e limitado para evitar crescimento exponencial a cada passo.

Isto modela a compressão e empilhamento de rocha.

### Colisão Transformante

Simula movimentos de deslizamento lateral:

1. **Separar velocidades em componentes**:
   - Normal: $v_n = (v_2 - v_1) · \hat{n}$
   - Tangencial: $v_t = (v_2 - v_1) - v_n · \hat{n}$

2. **Aplicar fricção**:
   a componente tangencial relativa é reduzida por um amortecimento suave.

3. **Deformação lateral**:
   a deformação é acumulada em `strain` sem encolher artificialmente o raio da placa a cada frame.

### Colisão Divergente

Simula rifteamento e dorsais oceânicas:

1. **Ridge push**:
   adiciona um pequeno empurrão na direção de separação.

2. **Afinamento crustal**:
   reduz a espessura gradualmente, com piso mínimo para manter estabilidade numérica.

## 5. Energia do Sistema

### Energia Cinética

Para cada colisão:

$$E_k = \frac{1}{2}μ (v_1 - v_2)^2$$

Onde μ é a massa reduzida:
$$μ = \frac{M_1 · M_2}{M_1 + M_2}$$

A energia é dissipada como calor e deformação.

### Energia Total

Aproximação discretizada:
$$E_{total} = \sum_{contatos} E_{dissipada}$$

O simulador também expõe a energia cinética atual do sistema:
$$E_{cinética} = \sum_i \frac{1}{2}M_i v_i^2$$

## 6. Condições de Contorno

### Wrapping Toroidal

O mapa simula uma superfície periódica:

```python
if x > width:
    x = x % width
if y > height:
    y = y % height
```

Isto evita bordas artificiais. A detecção de colisão também usa a menor distância periódica, então placas em lados opostos do mapa podem interagir corretamente.

## 7. Parâmetros Realistas vs. Simulador

### Comparação com a Terra Real

| Parâmetro | Terra Real | Simulador | Razão |
|-----------|-----------|-----------|-------|
| Vel. placa | 2-10 cm/ano | 0.01-0.15 km/ano | Escala reduzida |
| Tamanho | 100-600 km | 50-150 km | Simplificado |
| Espessura | 6-200 km | 50-200 km | Realista |
| Densidade | 2.7-3.3 | 2.7-3.3 | Realista |
| Fricção | Alta em zonas subducção | 0.02 | Aproximação |

### Escalamento de Tempo

Um "ano" de simulação não corresponde a um ano terrestre, mas mantém as relações físicas.

## 8. Limitações do Modelo

1. **2D vs 3D**: Simulação simplificada, sem profundidade completa
2. **Geometria**: Placas poligonais, não considerando curvatura
3. **Reologia**: Comportamento elástico/plástico simplificado
4. **Convecção**: Sem dinâmica mantélica interna
5. **Térmica**: Sem transferência de calor
6. **Magmatismo**: Não simula vulcanismo

## 9. Validação

O simulador pode ser validado contra:

- ✓ Conservação aproximada de momentum
- ✓ Dissipação realista de energia
- ✓ Tipos de colisão corretos baseado em cinemática
- ✓ Respostas plausíveis às colisões

## 10. Referências de Geofísica

- Wilson, J. T. (1966). "Did the Atlantic close and then re-open?"
- Cox, A., & Hart, R. B. (1986). "Plate Tectonics: How it Works"
- Turcotte, D. L., & Schubert, G. (2014). "Geodynamics" (3rd ed.)

---

**Nota**: Este simulador é educacional e simplificado. Para pesquisa geofísica real, use códigos GCM especializados como ASPECT ou Citcom.
