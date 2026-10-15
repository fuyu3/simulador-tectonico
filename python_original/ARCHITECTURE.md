# 🏗️ Arquitetura do Simulador

## Estrutura General

```
┌─────────────────────────────────────────────────────────┐
│         INTERFACE DO USUÁRIO (main.py)                  │
│    Menu interativo com 6 opções de operação             │
└──────────────────┬──────────────────────────────────────┘
                   │
        ┌──────────┼──────────┐
        │          │          │
        ▼          ▼          ▼
    [Simulator] [Visualizer] [Analysis]
        │          │          │
        └──────────┼──────────┘
                   │
┌──────────────────▼──────────────────┐
│   MOTOR DE SIMULAÇÃO (simulator.py) │
│  - Gerencia placas                  │
│  - Detecta colisões                 │
│  - Aplica forças                    │
│  - Atualiza estado                  │
└──────────────────┬──────────────────┘
                   │
        ┌──────────┼──────────┐
        │          │          │
        ▼          ▼          ▼
    [Plate]  [Collision] [Physics]
        │          │          │
        └──────────┼──────────┘
                   │
┌──────────────────▼──────────────────┐
│    REPRESENTAÇÃO (plate.py)         │
│  - Posição, velocidade              │
│  - Propriedades físicas             │
│  - Geometria (vértices)             │
│  - Histórico de colisões            │
└─────────────────────────────────────┘
```

## Componentes Principais

### 1. **plate.py** - Classe Plate
Representa uma única placa tectônica

**Atributos principais:**
- `plate_id`: Identificador único
- `center`: Posição (x, y)
- `velocity`: (vx, vy) em km/ano
- `size`: Raio da placa
- `vertices`: Vértices do polígono
- `thickness`: Espessura crustal
- `density`: Densidade (g/cm³)
- `rotation`: Ângulo de rotação
- `angular_velocity`: Velocidade angular
- `collisions`: Histórico de colisões

**Métodos:**
- `update_position(dt)`: Atualiza posição e rotação
- `get_mass()`: Calcula massa dinâmicament
- `get_boundary_box()`: Retorna limites
- `_rotate_and_translate_vertices()`: Atualiza geometria

---

### 2. **collision.py** - Sistema de Colisões
Detecta, classifica e resolve colisões

**Enum CollisionType:**
```
CONVERGENTE     # Placas se aproximam
DIVERGENTE      # Placas se afastam
TRANSFORMANTE   # Deslizamento lateral
NENHUMA         # Sem colisão
```

**Classe Collision:**
- `detect_collision()`: Quadtree ou broad-phase simples
- `get_collision_type()`: Classifica baseado em velocidades
- `resolve_collision()`: Aplica física apropriada

**Classe CollisionPhysics:**
- `calculate_stress()`: Stress acumulado
- `calculate_energy_release()`: Energia dissipada

---

### 3. **simulator.py** - TectonicSimulator
Orquestra toda a simulação

**Responsabilidades:**
1. **Geração**: `_generate_plates(num_plates)`
2. **Atualização**: `step()` - executa 1 passo
3. **Colisões**: `_handle_collisions()`
4. **Forças**: `_apply_mantle_drag()`
5. **Limites**: `_apply_boundary_conditions()`
6. **Análise**: `get_statistics()`, `get_plate_info()`

**Loop principal de cada passo:**
```
1. Atualizar posições de todas as placas
2. Detectar e resolver colisões
3. Aplicar arrasto mantélico
4. Aplicar wrapping toroidal
5. Incrementar tempo
```

---

### 4. **visualization.py** - Visualização e Análise

**TectonicVisualizer:**
- Matplotlib com 4 subplots
- Plot main: Mapa com placas
- Plot stats: Histórico de colisões
- Plot energy: Energia acumulada
- `create_animation()`: Cria animação com FuncAnimation

**DetailedAnalysis:**
- `print_plate_analysis()`: Info detalhada de 1 placa
- `print_simulation_summary()`: Resumo geral

---

### 5. **main.py** - Interface Interativa
Menu com 6 opções:

```
1. Executar simulação animada
   ├─ Cria TectonicSimulator
   ├─ Cria TectonicVisualizer
   └─ Executa animação com 500 frames

2. Executar simulação rápida
   ├─ 1000 passos sem visualização
   └─ Mostra resultado final

3. Analisar placa específica
   └─ DetailedAnalysis.print_plate_analysis()

4. Imprimir resumo
   └─ DetailedAnalysis.print_simulation_summary()

5. Configurar parâmetros
   └─ Entrada interativa do usuário

6. Sair
   └─ Exit
```

---

### 6. **example.py** - Exemplos Interativos
6 exemplos práticos:
1. Simulação básica
2. Análise de placa
3. Visualização estática
4. Resumo completo
5. Simulação animada
6. Análise de colisões

---

## Fluxo de Dados

### Inicialização
```
main.py 
  ├─ TectonicSimulator()
  │   ├─ _generate_plates(n)
  │   │   └─ loop: Plate(i, ...)
  │   └─ list[Plate]
  └─ TectonicVisualizer() [opcional]
```

### Executar Simulação
```
main.py 
  ├─ step() x N
  │   ├─ for plate in plates:
  │   │   └─ plate.update_position(dt)
  │   ├─ _handle_collisions()
  │   │   ├─ Collision.detect_collision()
  │   │   ├─ Collision.get_collision_type()
  │   │   └─ Collision.resolve_collision()
  │   ├─ _apply_mantle_drag()
  │   └─ _apply_boundary_conditions()
  └─ collision_events[]
```

### Visualização
```
main.py
  └─ TectonicVisualizer
      ├─ update_visualization()
      │   ├─ _plot_main()
      │   ├─ _plot_stats()
      │   └─ _plot_energy()
      └─ show() [matplotlib]
```

---

## Decisões de Design

### 1. **Representação 2D**
- Simplificação de um fenômeno 3D real
- Mais rápido de simular
- Suficiente para demonstração

### 2. **Geometria Poligonal**
- Vértices aleatórios para cada placa
- Mais realista que círculos
- Permite visualização interessante

### 3. **Wrapping Toroidal**
- Sem bordas artificiais
- Simula uma superfície periódica 2D
- Evita condições de contorno complexas

### 4. **Colisões Baseadas em Tipo**
- Convergente: frontal (subducção)
- Transformante: lateral (San Andreas)
- Divergente: afastamento (Mid-ocean ridges)

### 5. **Massa Dinâmica**
- Influencia resposta a colisões
- Realista: tamanho e densidade importam
- Não há "placas leves" demais

### 6. **Fricção Mantélica**
- Simula realidade: placas desaceleram
- Sem isto: placas acelerariam infinitamente
- Coeficiente: 0.02 (tuned para realismo)

---

## Performance

### Complexidade Computacional

| Operação | Complexidade | Notas |
|----------|-------------|-------|
| Update posição | O(n) | n = num_plates |
| Detect colisões | O(n²) | Broad phase simples |
| Resolve colisão | O(1) | Por colisão |
| Visualização | O(n) | Matplotlib |

### Benchmarks (8 placas)

| Operação | Tempo |
|----------|-------|
| 1 passo simulação | ~0.5 ms |
| 1000 passos | ~500 ms |
| Visualização frame | ~50 ms |

### Escalabilidade

- **4 placas**: Muito rápido (~1000 FPS)
- **8 placas**: Rápido (~200 FPS)
- **16 placas**: Moderado (~50 FPS)
- **20+ placas**: Lento (<10 FPS)

---

## Extensões Possíveis

### Curto Prazo (Fácil)
- [ ] Salvar/carregar simulação (JSON)
- [ ] Exportar dados (CSV)
- [ ] Mais tipos de colisão
- [ ] Customizar cores

### Médio Prazo (Moderado)
- [ ] Visualização 3D (Mayavi/PyVista)
- [ ] Web interface (Streamlit)
- [ ] Terremotos associados a colisões
- [ ] Vulcanismo simulado

### Longo Prazo (Difícil)
- [ ] Convecção mantélica 3D
- [ ] Dinâmica de fluídos realística
- [ ] Transferência de calor
- [ ] Integração com dados reais da Terra

---

## Testes

### Testes Implementados
- ✓ `test.py`: Verificação rápida e determinística
- ✓ Geração reprodutível com `seed`
- ✓ Classificação convergente, transformante e divergente
- ✓ Estabilidade geométrica sem deriva dos vértices
- ✓ Validação de estatísticas da simulação integrada

### Testes Sugeridos
- [ ] Conservação de momentum
- [ ] Dissipação de energia
- [ ] Validação contra dados reais
- [ ] Performance em larga escala

---

## Dependências

```
numpy          # Cálculos numéricos
matplotlib     # Visualização
    └─ figura, subplots, patches
    └─ animação com FuncAnimation
```

**Compatibilidade:**
- Python 3.7+
- NumPy 1.19+
- Matplotlib 3.3+

---

##Conceitos-Chave Implementados

### 1. **Detecção de Colisão Broad-Phase**
```python
if distance <= (r1 + r2 + threshold):
    # Pode haver colisão
```

### 2. **Classificação por Velocidade Relativa**
```
Componente normal (perpendicular ao contato)
Componente tangencial (paralela ao contato)
→ Classifica o tipo de colisão
```

### 3. **Resposta Proporcional à Massa**
```python
impulse = normal_response / (1 / mass1 + 1 / mass2)
```

### 4. **Wrapping Toroidal**
```python
position = position % map_size
```

---

**Diagrama Atualizado Periodicamente**
Última atualização: 2026-04-17
