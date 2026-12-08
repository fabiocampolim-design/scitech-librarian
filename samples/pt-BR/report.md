# Relatório de busca bibliográfica -- execução 20260828T160426

Gerado por scitech-librarian 3.7.0 (nível do relatório: simple). Todos os números abaixo são reproduzíveis a partir do diretório da execução arquivado `20260828T160426`.

| Item | Valor |
|---|---|
| Início da execução | 2026-08-28 16:04:26 (fuso horário desconhecido) |
| Versão da aquisição | 3.2 |
| Duração | 42 s |
| Arquivo de consultas | queries.example.json |
| Blocos | PSC, MLP, NOV, QC |
| Backends / fontes | openalex, arxiv, inspire |
| Modo | coleta completa, até 300 registros por bloco e backend |
| Filtro de veículos não curados | ligado |
| Consulta de acesso aberto | não executada |
| Métricas de periódicos | nenhuma (journals.py fetch) |
| Filtros | nenhum |
| Interrompida | não |

## Diagnóstico

Consulte o diagnóstico do arquivo antes de interpretar os resultados.

- 20260828T160426 / MLP / openalex: Provider reported 238 hits for 239 acquired rows.
- 45 registros mantidos para revisão de duplicatas. Enhancing Stability of Perovskite Solar Cells to Moisture by the Facile Hydrophobic Passivation; Localization and delocalization of light in photonic moiré lattices; Unveiling the crystallization kinetics in Ge-rich Ge\$\_x\$Te alloys by large scale simulations with a machine-learned interatomic potential; Comparison of intermediate-range order in GeO\$\_2\$ glass: molecular dynamics using machine-learning interatomic potential vs.\\ reverse Monte Carlo fitting to experimental data; Modeling Short-Range and Three-Membered Ring Structures in Lithium Borosilicate Glasses using Machine Learning Potential; Insights Into Radiation Damage in YBa\$\_2\$Cu\$\_3\$O\$\_\{7-δ\}\$ From Machine-Learned Interatomic Potentials; Large-scale first-principle simulations of amorphous indium oxide; A Unified Deep Neural Network Potential Capable of Predicting Thermal Conductivity of Silicon in Different Phases; Thermal Conductivity Modeling using Machine Learning Potentials: Application to Crystalline and Amorphous Silicon; Crystal-like thermal transport in amorphous carbon; A Systematic Approach to Generating Accurate Neural Network Potentials: the Case of Carbon; Neutron and X-ray Diffraction Reveal the Limits of Long-Range Machine Learning Potentials for Medium-Range Order in Silica Glass; Realistic atomistic structure of amorphous silicon from machine-learning-driven molecular dynamics; Density dependence of thermal conductivity in nanoporous and amorphous carbon with machine-learned molecular dynamics; Energy dissipation at the atomic scale explains how fracture energy depends on crack velocity in silica glass; The ab initio amorphous materials database: Empowering machine learning to decode diffusivity; Machine learning potential for predicting thermal conductivity of θ-phase and amorphous Tantalum Nitride; Role of Characteristic Length Scale in Interface Graphitization-Induced Wear Resistance of Diamond and Amorphous Carbon; Dynamic heterogeneity in sodium silicate melts via machine-learning potential; Atomic-scale factors that control the rate capability of nanostructured amorphous Si for high-energy-density batteries; AI-Aided Mapping of the Structure-Composition-Conductivity Relationships of Glass-Ceramic Lithium Thiophosphate Electrolytes; Experiment-driven atomistic materials modeling: A case study combining X-ray photoelectron spectroscopy and machine learning potentials to infer the structure of oxygen-rich amorphous carbon; When More Data Hurts: Optimizing Data Coverage While Mitigating Diversity Induced Underfitting in an Ultra-Fast Machine-Learned Potential; Liquid anomalies and Fragility of Supercooled Antimony; A high-efficiency neuroevolution potential for tobermorite and calcium silicate hydrate systems with ab initio accuracy; Softening of Vibrational Modes and Anharmonicity Induced Thermal Conductivity Reduction in a-Si:H at High Temperatures; Nuclear Quantum Effects in the Acetylene:Ammonia Plastic Co-crystal; Dependence of a cooling rate on structural and vibrational properties of amorphous silicon: A neural network potential-based molecular dynamics study; Desorption dynamics of interstellar molecule on amorphous solid water investigated by machine learning potential-based PaCS-MD simulation; Critical role of water in defect aggregation and chemical degradation of perovskite solar cells; Appearance of Mobility Edge in Self-Dual Quasiperiodic Lattices; Non-Hermitian delocalization in a 2D photonic quasicrystal; Reentrant delocalization transition in one-dimensional photonic quasicrystals; Interface states in two-dimensional quasicrystals with broken inversion symmetry; Spectral Distribution of one-dimensional Photonic Quasicrystals: The Role of Irrational Numbers; Critical states and anomalous wave transport in an aperiodic polariton monotile; Exploring light-induced phases of 2D materials in a modulated 1D quasicrystal; Analytical mobility edge in nonreciprocal quasiperiodic lattices with next-nearest-neighbor hopping; Non-diffusion transport in decoherent non-Hermitian quasicrystals; Efficient local classification of parity-based material topology; Exploring Aperiodic Order in Photonic Time Crystals; Diffraction and pseudospectra in non-Hermitian quasiperiodic lattices; Photonic band gaps and localization in two-dimensional metallic quasicrystals

## Estratégia de busca

Cada bloco é uma consulta estrutural -- uma conjunção de grupos de sinônimos, (a OR b) AND (c OR d) -- traduzida para a gramática nativa de cada backend. As cadeias abaixo são exatamente o que foi enviado (item 8 do PRISMA-S).

### Bloco PSC: Perovskite solar cell degradation under humidity

Finalidade: grounding block -- expect thousands of hits; use it to sanity-check that every backend is reachable and the counts are plausible

```
(perovskite solar cell OR halide perovskite photovoltaic) AND (degradation OR stability OR encapsulation) AND (humidity OR moisture OR water ingress)
```

| Backend | Cadeia de consulta enviada |
|---|---|
| openalex | ("perovskite solar cell" OR "halide perovskite photovoltaic") AND (degradation OR stability OR encapsulation) AND (humidity OR moisture OR "water ingress") |
| arxiv | (all:"perovskite solar cell" OR all:"halide perovskite photovoltaic") AND (all:"degradation" OR all:"stability" OR all:"encapsulation") |
| inspire | ("perovskite solar cell" or "halide perovskite photovoltaic") and ("degradation" or "stability" or "encapsulation") and ("humidity" or "moisture" or "water ingress") |

### Bloco MLP: Machine-learned interatomic potentials for amorphous materials

Finalidade: a narrower intersection -- expect hundreds; good for testing record fetch and RIS export

```
(machine learning potential OR machine-learned interatomic potential OR neural network potential) AND (amorphous OR glass OR disordered solid) AND (molecular dynamics OR structure prediction)
```

O arXiv recebe apenas os grupos \[0, 1\] (limitação de booleanos aninhados).

| Backend | Cadeia de consulta enviada |
|---|---|
| openalex | ("machine learning potential" OR "machine-learned interatomic potential" OR "neural network potential") AND (amorphous OR glass OR "disordered solid") AND ("molecular dynamics" OR "structure prediction") |
| arxiv | (all:"machine learning potential" OR all:"machine-learned interatomic potential" OR all:"neural network potential") AND (all:"amorphous" OR all:"glass" OR all:"disordered solid") |
| inspire | ("machine learning potential" or "machine-learned interatomic potential" or "neural network potential") and ("amorphous" or "glass" or "disordered solid") and ("molecular dynamics" or "structure prediction") |

### Bloco NOV: EXAMPLE NOVELTY CHECK: origami metamaterials as topological acoustic pumps

Finalidade: novelty-check pattern -- a SMALL number is the good outcome; read every hit by hand before claiming a gap

```
(origami OR kirigami) AND (acoustic metamaterial OR phononic crystal) AND (topological pumping OR Thouless pump OR edge state)
```

| Backend | Cadeia de consulta enviada |
|---|---|
| openalex | (origami OR kirigami) AND ("acoustic metamaterial" OR "phononic crystal") AND ("topological pumping" OR "Thouless pump" OR "edge state") |
| arxiv | (all:"origami" OR all:"kirigami") AND (all:"acoustic metamaterial" OR all:"phononic crystal") |
| inspire | ("origami" or "kirigami") and ("acoustic metamaterial" or "phononic crystal") and ("topological pumping" or "Thouless pump" or "edge state") |

### Bloco QC: Quasicrystal photonics (arXiv-tuned example)

Finalidade: demonstrates arxiv_groups: arXiv chokes on deeply nested booleans, so name the two groups it should get

```
(quasicrystal OR quasiperiodic lattice) AND (photonic OR waveguide OR optical lattice) AND (localization OR critical states OR fractal spectrum)
```

O arXiv recebe apenas os grupos \[0, 2\] (limitação de booleanos aninhados).

| Backend | Cadeia de consulta enviada |
|---|---|
| openalex | (quasicrystal OR "quasiperiodic lattice") AND (photonic OR waveguide OR "optical lattice") AND (localization OR "critical states" OR "fractal spectrum") |
| arxiv | (all:"quasicrystal" OR all:"quasiperiodic lattice") AND (all:"localization" OR all:"critical states" OR all:"fractal spectrum") |
| inspire | ("quasicrystal" or "quasiperiodic lattice") and ("photonic" or "waveguide" or "optical lattice") and ("localization" or "critical states" or "fractal spectrum") |

## Resumo dos resultados

| Bloco | openalex | arxiv | inspire | Resultados das bases | Recuperados | Únicos |
|---|---|---|---|---|---|---|
| PSC | 4.569 | 175 | 0 | 4.744 | 475 | 474 |
| MLP | 238 | 138 | 0 | 376 | 377 | 315 |
| NOV | 0 | 0 | 0 | 0 | 0 | 0 |
| QC | 154 | 414 | 17 | 585 | 471 | 439 |
| Total | 4.961 | 727 | 17 | 5.705 | 1.323 | 1.228 |

As contagens de identificação dependem da cobertura das bases e da sintaxe da consulta. Os registros recuperados foram baixados ou importados antes do filtro de veículos. Os únicos são as referências mantidas após a deduplicação.

Chamadas com falha: MLP/openalex.

## Fluxo PRISMA 2020

```
IDENTIFICAÇÃO
+------------------------------------------+     +------------------------------------------+
| Registros identificados em bases de      |     | Registros removidos antes da triagem:    |
| dados                                    |     | ferramentas de automação (filtro de      |
| (n = 5.705)                              |     | veículos) (n = 37)                       |
| openalex: 4.961                          |     | duplicatas removidas (n = 58)            |
| arxiv: 727                               | --> +------------------------------------------+
| inspire: 17                              |
| Registros das bases obtidos (n = 1.323)  |
| Resultados das bases não obtidos (n =    |
| --)                                      |
+------------------------------------------+
                      |
                      v
TRIAGEM
+------------------------------------------+     +------------------------------------------+
| Registros únicos obtidos (n = 1.228)     |     | Registros excluídos (n = --)             |
| Registros triados (n = --)               | --> +------------------------------------------+
+------------------------------------------+
                      |
                      v
+------------------------------------------+     +------------------------------------------+
| Relatos buscados para recuperação (n =   |     | Relatos não recuperados (n = --)         |
| --)                                      | --> +------------------------------------------+
+------------------------------------------+
                      |
                      v
+------------------------------------------+     +------------------------------------------+
| Relatos avaliados quanto à elegibilidade |     | Relatos excluídos:                       |
| (n = --)                                 | --> | (n = --)                                 |
+------------------------------------------+     +------------------------------------------+
                      |
                      v
INCLUÍDOS
+------------------------------------------+
| Estudos incluídos na revisão (n = --)    |
| Relatos dos estudos incluídos (n = --)   |
+------------------------------------------+
```

| Etapa | n |
|---|---|
| Registros identificados em bases de dados | 5.705 |
|   openalex | 4.961 |
|   arxiv | 727 |
|   inspire | 17 |
| Registros recuperados (baixados / importados) | 1.323 |
| Registros das bases obtidos | 1.323 |
| Resultados das bases não obtidos | -- |
| Removidos antes da triagem: automação (veículos não curados) | 37 |
| Removidos antes da triagem: duplicatas | 58 |
| Registros a triar (únicos) | 1.228 |
| Registros triados | -- |
| Registros excluídos na triagem | -- |
| Relatos buscados para recuperação | -- |
| Relatos não recuperados | -- |
| Relatos avaliados quanto à elegibilidade | -- |
| Relatos excluídos: | -- |
| Estudos incluídos | -- |
| Relatos dos estudos incluídos | -- |

As contagens manuais vêm de prisma.json. '--' indica uma contagem desconhecida ou provisória. Os resultados identificados são os informados pelas bases. Os registros recuperados incluem os baixados até o limite definido por `--limit` e os importados manualmente.

### Lista de verificação PRISMA-S para relato da busca

| Item | Requisito | Esta busca |
|---|---|---|
| 1 | Nome da base de dados | openalex, arxiv, inspire (APIs públicas documentadas) |
| 2 | Busca em múltiplas bases | 3 bases de dados, uma consulta estrutural por bloco traduzida para cada gramática nativa; ver Estratégia de busca |
| 3 | Registros de estudos | não registrado |
| 4 | Recursos on-line e navegação | nenhum registrado |
| 5 | Busca por citações | não registrado |
| 6 | Contatos | nenhum registrado |
| 7 | Outros métodos | não registrado |
| 8 | Estratégias de busca completas | relatadas literalmente por backend em Estratégia de busca; arquivadas em queries.json |
| 9 | Limites e restrições | download de registros limitado a 300 por bloco e backend, na ordem do provedor |
| 10 | Filtros de busca | não registrado |
| 11 | Trabalhos anteriores | não registrado |
| 12 | Atualizações | Histórico de contagens indisponível |
| 13 | Datas das buscas | buscado em 2026-08-28 16:04:26 |
| 14 | Revisão por pares | não registrado |
| 15 | Total de registros | 5.705 identificados em bases de dados; 1.323 recuperados; 1.228 únicos |
| 16 | Deduplicação | Correspondência de DOI ou de título completo, ano e autores; 58 duplicatas removidas |

## 10 principais registros por bloco

Deduplicados entre fontes, ordenados por Citações. O conjunto completo está em all_records.csv / .ris.

### Bloco PSC (474 únicos)

| Título | Autores | Ano | Veículo | Citações | DOI |
|---|---|---|---|---|---|
| Incorporation of rubidium cations into perovskite solar cells improves photovoltaic performance | Michael Saliba; Taisuke Matsui; Konrad Domanski et al. | 2016 | Science | 3.691 | [10.1126/science.aah5557](https://doi.org/10.1126/science.aah5557) |
| High-efficiency two-dimensional Ruddlesden–Popper perovskite solar cells | Hsinhan Tsai; Wanyi Nie; Jean‐Christophe Blancon et al. | 2016 | Nature | 3.361 | [10.1038/nature18306](https://doi.org/10.1038/nature18306) |
| Efficient, stable and scalable perovskite solar cells using poly(3-hexylthiophene) | Eui Hyuk Jung; Nam Joong Jeon; Eun Young Park et al. | 2019 | Nature | 2.318 | [10.1038/s41586-019-1036-3](https://doi.org/10.1038/s41586-019-1036-3) |
| A Layered Hybrid Perovskite Solar‐Cell Absorber with Enhanced Moisture Stability | Ian C. P. Smith; Eric T. Hoke; Diego Solís-Ibarra et al. | 2014 | Angewandte Chemie International Edition | 2.006 | [10.1002/anie.201406466](https://doi.org/10.1002/anie.201406466) |
| Review of recent progress in chemical stability of perovskite solar cells | Guangda Niu; Xudong Guo; Liduo Wang | 2014 | Journal of Materials Chemistry A | 1.945 | [10.1039/c4ta04994b](https://doi.org/10.1039/c4ta04994b) |
| Understanding Degradation Mechanisms and Improving Stability of Perovskite Photovoltaics | Caleb C. Boyd; Rongrong Cheacharoen; Tomas Leijtens et al. | 2018 | Chemical Reviews | 1.767 | [10.1021/acs.chemrev.8b00336](https://doi.org/10.1021/acs.chemrev.8b00336) |
| Formamidinium and Cesium Hybridization for Photo‐ and Moisture‐Stable Perovskite Solar Cell | Jin‐Wook Lee; Deok‐Hwan Kim; Hui‐Seon Kim et al. | 2015 | Advanced Energy Materials | 1.661 | [10.1002/aenm.201501310](https://doi.org/10.1002/aenm.201501310) |
| 23.6%-efficient monolithic perovskite/silicon tandem solar cells with improved stability | Kevin A. Bush; Axel F. Palmstrom; Zhengshan J. Yu et al. | 2017 | Nature Energy | 1.533 | [10.1038/nenergy.2017.9](https://doi.org/10.1038/nenergy.2017.9) |
| Investigation of CH 3 NH 3 PbI 3 Degradation Rates and Mechanisms in Controlled Humidity Environments Using in Situ Techniques | Jinli Yang; Braden D. Siempelkamp; Dianyi Liu et al. | 2015 | ACS Nano | 1.342 | [10.1021/nn506864k](https://doi.org/10.1021/nn506864k) |
| Carbon Nanotube/Polymer Composites as a Highly Stable Hole Collection Layer in Perovskite Solar Cells | Severin N. Habisreutinger; Tomas Leijtens; Giles E. Eperon et al. | 2014 | Nano Letters | 1.198 | [10.1021/nl501982b](https://doi.org/10.1021/nl501982b) |

### Bloco MLP (315 únicos)

| Título | Autores | Ano | Veículo | Citações | DOI |
|---|---|---|---|---|---|
| Atom-centered symmetry functions for constructing high-dimensional neural network potentials | Jörg Behler | 2011 | The Journal of Chemical Physics | 1.644 | [10.1063/1.3553717](https://doi.org/10.1063/1.3553717) |
| Realistic Atomistic Structure of Amorphous Silicon from Machine-Learning-Driven Molecular Dynamics | Volker L. Deringer; Noam Bernstein; Albert P. Bartók et al. | 2018 | The Journal of Physical Chemistry Letters | 269 | [10.1021/acs.jpclett.8b00902](https://doi.org/10.1021/acs.jpclett.8b00902) |
| Machine-learned interatomic potentials by active learning: amorphous and liquid hafnium dioxide | Ganesh Sivaraman; Anand Narayanan Krishnamoorthy; Matthias Baur et al. | 2020 | npj Computational Materials | 185 | [10.1038/s41524-020-00367-7](https://doi.org/10.1038/s41524-020-00367-7) |
| Machine-learned interatomic potentials by active learning: amorphous and liquid hafnium dioxide | Ganesh Sivaraman; Anand Narayanan Krishnamoorthy; Matthias Baur et al. | 2019 | Cambridge University Engineering Department Publications Database | 184 | [10.17863/cam.55408](https://doi.org/10.17863/cam.55408) |
| Growth Mechanism and Origin of High \$sp\^3\$ Content in Tetrahedral Amorphous Carbon | Miguel A. Caro; Volker L. Deringer; Jari Koskinen et al. | 2018 | Phys. Rev. Lett. 120, 166101 (2018) | 178 | [10.1103/PhysRevLett.120.166101](https://doi.org/10.1103/PhysRevLett.120.166101) |
| Constructing first-principles phase diagrams of amorphous LixSi using machine-learning-assisted sampling with an evolutionary algorithm | Nongnuch Artrith; Alexander Urban; Gerbrand Ceder | 2018 | The Journal of Chemical Physics 148 (24), 241711 2018 | 155 | [10.1063/1.5017661](https://doi.org/10.1063/1.5017661) |
| Study of Li atom diffusion in amorphous Li3PO4 with neural network potential | Wenwen Li; Yasunobu Ando; Emi Minamitani et al. | 2017 | The Journal of Chemical Physics | 154 | [10.1063/1.4997242](https://doi.org/10.1063/1.4997242) |
| Impact of the Local Environment on Li Ion Transport in Inorganic Components of Solid Electrolyte Interphases | Taiping Hu; Jianxin Tian; Fuzhi Dai et al. | 2022 | Journal of the American Chemical Society | 107 | [10.1021/jacs.2c11521](https://doi.org/10.1021/jacs.2c11521) |
| Thermal conductivity modeling using machine learning potentials: application to crystalline and amorphous silicon | Xin Qian; Shiyu Peng; Xiaobo Li et al. | 2019 | Materials Today Physics | 103 | [10.1016/j.mtphys.2019.100140](https://doi.org/10.1016/j.mtphys.2019.100140) |
| A unified deep neural network potential capable of predicting thermal conductivity of silicon in different phases | Ruiyang Li; Eungkyu Lee; Tengfei Luo | 2020 | Materials Today Physics | 102 | [10.1016/j.mtphys.2020.100181](https://doi.org/10.1016/j.mtphys.2020.100181) |

### Bloco QC (439 únicos)

| Título | Autores | Ano | Veículo | Citações | DOI |
|---|---|---|---|---|---|
| Hyperuniform states of matter | Salvatore Torquato | 2018 | Physics Reports | 485 | [10.1016/j.physrep.2018.03.001](https://doi.org/10.1016/j.physrep.2018.03.001) |
| Localization and delocalization of light in photonic moire lattices | Peng Wang; Yuanlin Zheng; Xianfeng Chen et al. | 2020 | Nature 577, 42-46(2020) | 482 | [10.1038/s41586-019-1851-6](https://doi.org/10.1038/s41586-019-1851-6) |
| Delocalization of a disordered bosonic system by repulsive interactions | B. Deissler; Matteo Zaccanti; G. Roati et al. | 2010 | Nature Physics | 273 | [10.1038/nphys1635](https://doi.org/10.1038/nphys1635) |
| Topological triple phase transition in non-Hermitian Floquet quasicrystals | Sebastian Weidemann; Mark Kremer; Stefano Longhi et al. | 2022 | Nature | 225 | [10.1038/s41586-021-04253-0](https://doi.org/10.1038/s41586-021-04253-0) |
| Disorder-Enhanced Transport in Photonic Quasicrystals | Liad Levi; Mikael C. Rechtsman; Barak Freedman et al. | 2011 | Science | 205 | [10.1126/science.1202977](https://doi.org/10.1126/science.1202977) |
| Generalized Aubry-André self-duality and mobility edges in non-Hermitian quasiperiodic lattices | Tong Liu; Hao Guo; Yong Pu et al. | 2020 | Physical review. B./Physical review. B | 148 | [10.1103/physrevb.102.024205](https://doi.org/10.1103/physrevb.102.024205) |
| Simulating non-Hermitian quasicrystals with single-photon quantum walks | Quan Lin; Tianyu Li; Lei Xiao et al. | 2021 | Phys. Rev. Lett. 129, 113601 (2022) | 136 | [10.1103/PhysRevLett.129.113601](https://doi.org/10.1103/PhysRevLett.129.113601) |
| Localization and delocalization of light in photonic moiré lattices | Peng Wang; Yuanlin Zheng; Xianfeng Chen et al. | 2020 | LA Referencia (Red Federada de Repositorios Institucionales de Publicaciones Científicas) | 121 | [(link)](https://openalex.org/W3102201054) |
| Bose-Einstein Condensates in Optical Quasicrystal Lattices | Laurent Sanchez-Palencia; Luis Santos | 2005 | Physical Review A 72 (2005) 053607 | 117 | [10.1103/PhysRevA.72.053607](https://doi.org/10.1103/PhysRevA.72.053607) |
| Observing Localization in a 2D Quasicrystalline Optical Lattice | Matteo Sbroscia; Konrad Viebahn; Edward Carter et al. | 2020 | Physical Review Letters | 105 | [10.1103/physrevlett.125.200604](https://doi.org/10.1103/physrevlett.125.200604) |

## Sugestões

- Falha nas chamadas (openalex). Para uma execução parcial finalizada, repita o comando original com `--retry-of 20260828T160426`.
- Bloco PSC: openalex 4.569 acertos -- provavelmente um termo genérico está por trás disso; restrinja um grupo ou acrescente um mais específico antes de ler. Obtenha a aprovação do pesquisador para o novo escopo e execute uma busca independente.
- Bloco PSC: as contagens diferem \>20x entre backends (175 a 4.569); gramática e cobertura divergem, portanto não compare esses números -- descubra aqui, cite uma única fonte.
- Bloco NOV: zero acertos em todos os backends. Ou a interseção é realmente vazia (um achado -- verifique os sinônimos primeiro) ou um grupo é estreito demais; tente remover um grupo e executar de novo. Obtenha a aprovação do pesquisador para o novo escopo e execute uma busca independente.
- Bloco QC: as contagens diferem \>20x entre backends (17 a 414); gramática e cobertura divergem, portanto não compare esses números -- descubra aqui, cite uma única fonte.
- 2 par(es) bloco/backend atingiram o limite `--limit` (300); aumente-o (maior total 4.569) se precisar de mais registros. Obtenha a aprovação do pesquisador para o novo escopo e execute uma busca independente.
- Obtenha a aprovação do pesquisador antes de adicionar bases ou ampliar a busca. Execute a busca revisada de forma independente.
- Use `project.py oa` para registros salvos no projeto. Uma nova tentativa da mesma aquisição também pode obter links do Unpaywall com `--pdfs` (opcionalmente `--pdf-blocks`).
- As etapas manuais do fluxo PRISMA estão vazias: preencha prisma.json (triados / excluídos / avaliados / incluídos) e execute report.py de novo para completar o diagrama.
- Nenhuma métrica de periódico registrada; execute `python journals.py fetch` (OpenAlex, sem chave) para acrescentar indicadores do tipo fator de impacto e habilitar `--min-metric`.
