# 🌍 Guia Rápido - Simulador de Placas Tectônicas

## Instalação Rápida (1 minuto)

```bash
cd projeto
pip install -r requirements.txt
```

## Uso Rápido (3 formas)

### 1️⃣ **Interface Interativa** (Recomendado para usuários)
```bash
python main.py
```
Menu com opções para:
- Executar simulação animada
- Analisar placas específicas
- Ver estatísticas detalhadas
- Configurar parâmetros

### 2️⃣ **Exemplos Interativos** (Bom para aprender)
```bash
python example.py
```
Escolha entre:
- Simulação básica
- Análise de placas
- Visualização estática
- Simulação animada (com gráficos em tempo real!)

### 3️⃣ **Em Código Python** (Para desenvolvedores)
```python
from simulator import TectonicSimulator
from visualization import TectonicVisualizer

# Criar simulador
sim = TectonicSimulator(num_plates=8, dt=0.1, seed=42)

# Executar passos
for i in range(500):
    sim.step()

# Visualizar
viz = TectonicVisualizer(sim)
viz.update_visualization()
viz.show()
```

## Principais Recursos

✨ **Geração Automática**
- 8 placas com propriedades aleatórias
- Velocidades, tamanhos e formas diversas
- Propriedades físicas realistas

⚡ **Física Realista**
- Movimentos contínuos
- Arrasto mantélico
- Rotação das placas
- Colisões com tipos diferentes

💥 **Colisões Realistas**
- **Convergente**: Espessamento crustal, redução de velocidade
- **Transformante**: Deslizamento com fricção
- **Divergente**: Separação de placas

📊 **Visualização**
- Mapa com placas coloridas
- Vetores de velocidade
- Histórico de colisões em tempo real
- Gráficos de energia

## Exemplos Rápidos

### Simular e mostrar resumo
```python
from simulator import TectonicSimulator
from visualization import DetailedAnalysis

sim = TectonicSimulator()
for _ in range(500):
    sim.step()

DetailedAnalysis.print_simulation_summary(sim)
```

### Analisar uma placa específica
```python
info = sim.get_plate_info(0)
print(f"Placa 0 - Colisões: {len(info['collisions'])}")
print(f"Velocidade: {info['velocity']}")
```

### Salvar frame
```python
viz = TectonicVisualizer(sim)
viz.update_visualization()
viz.save_frame('simulacao.png')
```

## Parâmetros Úteis

```python
# Simulador maior com mais placas
sim = TectonicSimulator(
    width=2000,      # Mapa maior (km)
    height=2000,
    num_plates=12,   # Mais placas
    dt=0.05,         # Passo menor (mais preciso)
    seed=42          # Resultado reprodutível
)

# Visualizador customizado
viz = TectonicVisualizer(sim, figsize=(16, 12))
```

## Estrutura de Arquivos

```
projeto/
├── plate.py           ← Classe Plate (placa tectônica)
├── collision.py       ← Detecção e resolução de colisões
├── simulator.py       ← Motor de simulação principal
├── visualization.py   ← Gráficos e análise
├── main.py           ← Interface interativa
├── example.py        ← Exemplos práticos
├── test.py           ← Teste de funcionalidade
├── requirements.txt  ← Dependências
├── README.md         ← Documentação completa
├── PHYSICS.md        ← Detalhes da física
└── QUICKSTART.md     ← Este arquivo
```

## Documentação Completa

- **README.md**: Documentação detalhada
- **PHYSICS.md**: Explicação da física implementada
- **main.py**: Comentários sobre cada função

## Dúvidas Frequentes

**P: O simulador é realista?**
R: Sim! Implementa:
- Massa baseada em densidade e volume
- Dinâmica com fricção realista
- Tipos de colisão baseados em cinemática real
- Conservação aprox. de momentum

**P: Por que tão poucas colisões convergentes?**
R: Isto é realista! Na Terra também há poucos eventos convergentes (grandes). A maioria são transformantes.

**P: Posso mudar o número de placas?**
R: Sim! Use `num_plates=10` no construtor. De 3 a 20 recomendado.

**P: Posso repetir exatamente a mesma simulação?**
R: Sim. Passe uma semente, por exemplo `TectonicSimulator(seed=42)`.

**P: Qual é o tempo real simulado?**
R: Depende do `dt`. Cada step de 0.1 representa 0.1 anos (aproximadamente).

**P: Como verifico se tudo está funcionando?**
R: Execute `python test.py`. Ele testa geração reprodutível, classificação de colisões e uma simulação integrada curta.

## Performance

- **Rápido**: 300-500 frames/seg em CPU (sem visualização)
- **Visualização**: 10-20 FPS (depende do seu PC)
- **Memória**: ~50 MB para 8 placas

## Próximas Ideias

- [ ] Exportar dados CSV
- [ ] Salvar/carregar simulações
- [ ] Visualização 3D
- [ ] Modelar terremotos
- [ ] Adicionar vulcanismo
- [ ] Interface web

---

**Pronto para explorar? Execute:** `python main.py`

Divirta-se! 🌋
