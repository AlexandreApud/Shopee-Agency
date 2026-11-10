# 📘 Manual Técnico e Auditoria: Como o Lead Time da Shopee é Calculado

**Programa de Excelência Shopee SPX | Agência de Coleta e Retirada**  
*Documento de Auditoria Operacional, Fórmulas Matemáticas e Guia de Alinhamento com a Shopee*

---

## 1. Fundamentação e Comunicado Oficial

De acordo com o comunicado oficial emitido pela Shopee referente ao **Programa de Excelência**:

> *"O indicador considera o tempo médio dos pacotes recebidos pela agência ao longo de todo o mês. Portanto, o resultado não é determinado exclusivamente pelo tempo de permanência de um único pacote, mas sim pelo conjunto de todos os pacotes recebidos e processados durante o período.*  
> *Além disso, o cálculo do Lead Time também será realizado com base nos horários de funcionamento informados por cada agência. Dessa forma, o período considerado no cálculo respeitará a jornada operacional cadastrada para cada ponto.*  
> *Por esse motivo, é fundamental que os horários de funcionamento informados estejam corretos e atualizados, garantindo que o cálculo reflita adequadamente a operação de cada agência."*

---

## 2. A Fórmula Matemática Oficial

O Lead Time pontuado pela Shopee é a **Média Aritmética Ponderada** do tempo útil de todos os pacotes despachados no mês:

$$\text{Lead Time Médio Mensal} = \frac{\sum_{i=1}^{N} \text{Tempo Útil do Pacote } i}{N}$$

Onde:
* **$N$**: Quantidade total de pacotes de Drop-off (vendedores e devoluções) despachados ao longo do mês civil.
* **$\text{Tempo Útil do Pacote } i$**: Intervalo de tempo decorrido entre a entrada (`inbound_time` / bipe na agência) e a saída (`outbound_time` / bipe de coleta pelo caminhão), **contabilizado estritamente dentro da jornada de funcionamento homologada da agência**.

### Regras de Desconto Obrigatórias (Jornada da Agência):
1. **Período Noturno:** Todo o tempo em que a agência permanece fechada (ex: das 20:00 às 08:00 do dia seguinte) tem **valor ZERO** no cálculo.
2. **Domingos:** Como a agência não abre aos domingos, o domingo inteiro (24 horas) tem **valor ZERO**.
3. **Sábados:** Contabiliza estritamente a janela das 09:00 às 15:00 (6 horas úteis). O restante do sábado tem **valor ZERO**.
4. **Escopo Operacional:** O SLA de Lead Time se aplica **exclusivamente a Drop-off (postagens e devoluções)**. Pacotes de retirada de compradores (*Self-Collection*) não entram no Lead Time de coleta, pois a agência não tem controle sobre o momento em que o comprador virá retirar.

---

## 3. Exemplos Práticos Numéricos

### Exemplo A: Pacote Despachado no Mesmo Dia (Sameday)
* **Entrada na Agência:** Segunda-feira às `09:30`
* **Saída no Caminhão:** Segunda-feira às `16:30`
* **Jornada do Dia:** Segunda-feira (08:00 às 20:00)
* **Cálculo:** Das 09:30 às 16:30 = **7 horas e 00 minutos** de Lead Time útil.

---

### Exemplo B: Pacote Recebido à Tarde e Coletado na Manhã Seguinte (Overnight)
* **Entrada na Agência:** Segunda-feira às `15:00`
* **Caminhão do Dia:** Já havia passado às `11:30`
* **Fechamento da Agência:** `20:00`
* **Abertura da Agência na Terça:** `08:00`
* **Saída no Caminhão:** Terça-feira às `11:00`

**Demonstrativo do cálculo:**
1. **Segunda-feira:** Das 15:00 às 20:00 = **5 horas úteis**.
2. **Madrugada (20:00 às 08:00):** Agência fechada = **0 horas**.
3. **Terça-feira:** Das 08:00 às 11:00 = **3 horas úteis**.
* **Lead Time Útil Total = 5h + 0h + 3h = 8 horas úteis.**
*(Atenção: em tempo corrido 24h, esse pacote ficou 20 horas na agência, mas em Lead Time Útil computa apenas 8 horas).*

---

### Exemplo C: Pacote de Final de Semana (Sexta à Tarde para Segunda)
* **Entrada na Agência:** Sexta-feira às `17:00`
* **Saída no Caminhão:** Segunda-feira às `11:30`
* **Fechamento Sexta:** `20:00`
* **Sábado:** Aberto das `09:00` às `15:00` (6 horas)
* **Domingo:** Fechado (0 horas)
* **Segunda:** Aberto às `08:00`, coleta às `11:30` (3h30)

**Demonstrativo do cálculo:**
1. **Sexta-feira:** 17:00 às 20:00 = **3 horas úteis**.
2. **Sábado:** 09:00 às 15:00 = **6 horas úteis**.
3. **Domingo:** Fechado = **0 horas**.
4. **Segunda-feira:** 08:00 às 11:30 = **3 horas e 30 minutos úteis**.
* **Lead Time Útil Total = 3h + 6h + 0h + 3h30 = 12 horas e 30 minutos úteis.**
*(Em tempo corrido, seriam 66 horas e 30 minutos!).*

---

## 4. Por que a Shopee Aponta que o seu Lead Time é Superior a 14 Horas?

Se a equipe da Shopee está informando que o seu Lead Time mensal está em **14, 15 ou 16 horas**, existem **4 causas técnicas e operacionais** identificadas que explicam essa discrepância:

```
┌─────────────────────────────────────────────────────────────────────────────┐
│              DIAGNÓSTICO DAS 4 CAUSAS PARA LEAD TIME > 14 HORAS             │
├─────────────────────────────────────────────────────────────────────────────┤
│ 1. HORÁRIO DO CAMINHÃO VS. CURVA DE ENTRADA (Causa Operacional Real)        │
│    Se o caminhão passa de manhã (ex: 11h), todos os pacotes da tarde        │
│    acumulam as horas da tarde anterior + manhã seguinte (> 12h a 15h úteis).│
│                                                                             │
│ 2. HORÁRIO DA AGÊNCIA DESATUALIZADO NO CADASTRO DA SHOPEE                   │
│    A Shopee alerta explicitamente que o cálculo depende do horário cadastrado.│
│    Se no sistema SPX constar 24h, domingo aberto ou fechamento às 22h, o    │
│    algoritmo da Shopee calcula como tempo corrido (> 18h).                  │
│                                                                             │
│ 3. PACOTES ESQUECIDOS / RETIDOS NO ESTOQUE (Outliers Críticos)              │
│    Poucos pacotes parados por dias puxam a média aritmética drasticamente.   │
│                                                                             │
│ 4. ERRO DE BIPE DO MOTORISTA NA COLETA                                      │
│    Pacotes coletados pelo caminhão sem bipe na agência, que só recebem      │
│    baixa no Galpão HUB (Cross-Docking) 1 ou 2 dias depois.                  │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Detalhamento das Causas:

### 🔴 Causa 1: O Efeito "Caminhão Cedo" vs. "Pico da Tarde"
Analisando a curva horária de pacotes da agência:
* O maior fluxo de vendedores entregando mercadorias ocorre entre as **14:00 e as 18:30** (mais de 65% do volume diário).
* Se o motorista da Shopee passa para coletar às **11:00 ou 12:00 da manhã**:
  * Os pacotes que chegam após o caminhão vão obrigatoriamente dormir na agência.
  * Um pacote que chega às 14:00 e sai às 12:00 do dia seguinte acumula:
    * Dia 1: 14:00 às 20:00 = 6 horas úteis.
    * Dia 2: 08:00 às 12:00 = 4 horas úteis.
    * **Total Útil = 10 horas**.
  * Se o caminhão atrasa e passa às 15:30 no dia seguinte:
    * Dia 1 (6h) + Dia 2 (7h30) = **13 horas e 30 minutos úteis**.
  * Se houver pacotes recebidos na sexta-feira ou sábado que só saem na segunda-feira à tarde:
    * Sexta (4h) + Sábado (6h) + Segunda (7h) = **17 horas úteis!**
* **Impacto:** Como mais da metade dos pacotes da agência entra depois da passagem do caminhão, a média ponderada do mês inteiro é puxada para a faixa de **13h a 15h úteis**.

---

### 🔴 Causa 2: Cadastro de Horário Incorreto na Shopee (Alerta do Comunicado)
O comunicado da Shopee ressalta expressamente:
> *"Por esse motivo, é fundamental que os horários de funcionamento informados estejam corretos e atualizados..."*

Se na base de dados da Shopee a sua agência estiver configurada com:
* Funcionamento 24 horas;
* Fechamento às 22:00 ou 23:00;
* Abertura aos Domingos;
* Ou sem desconto de expediente configurado;

O robô de cálculo da Shopee estará calculando o tempo **corrido (relógio bruto)**. Em tempo corrido, qualquer pacote que dorme na agência acumula entre 18h e 24h, fazendo o Lead Time parecer superior a 14h com extrema facilidade.

---

### 🔴 Causa 3: Bipes Atrasados no HUB Shopee (Outliers de Sistema)
* Às vezes, o motorista da transportadora carrega sacas de pacotes mas **não realiza o bipe de saída de todos os pacotes dentro da agência**.
* Esses pacotes só recebem o bipe de baixa quando a saca é aberta no Centro de Distribuição / Cross-docking da Shopee (muitas vezes 24h a 48h depois).
* Para o sistema da Shopee, o pacote "ficou parado na agência" durante todo esse período. Como a média é aritmética simples, **apenas 20 pacotes com bipe atrasado de 30 horas são suficientes para elevar a média de milhares de pacotes em várias horas**.

---

### 🔴 Causa 4: Inclusão Indevida de Pacotes de Retirada (Collection)
* No modelo PUDO, os pacotes que os compradores vão retirar na agência demoram em média de **2 a 5 dias** para serem retirados.
* Se a equipe da Shopee por equívoco puxou um relatório geral da agência sem filtrar a coluna de tipo de serviço (misturando Postagens de Vendedores com Retiradas de Compradores), a média mensal ultrapassará 20 horas facilmente.

---

## 5. Como Auditar os Dados e Contestar a Pontuação

Utilize o **Shopee Agency Pro** para comprovar com números exatos a operação da agência:

### Passo 1: Verificar se os Horários no App Estão Idênticos ao Cadastrado
1. Abra o **Shopee Agency Pro**.
2. Clique no botão de cabeçalho `🕒 Horário Útil: ... ⚙️ Alterar`.
3. Certifique-se de que o horário de Outubro/2026 está configurado como `08:00 às 19:30` (ou `20:00`) e Sábado `09:00 às 15:00`.

### Passo 2: Exportar a Auditoria Completa em Excel
1. Vá até a **Aba 3 (Relatórios & Otimização)**.
2. Selecione o mês auditado no seletor (ex: `2026-10`).
3. Clique em **`📊 Exportar Relatório Analítico (Excel)`**.
4. Abra o arquivo gerado e analise as abas:
   * **`Lead_Time_Semanal`**: Mostra o Lead Time útil semana a semana (Semana 1, 2, 3, etc.).
   * **`Curva_Horaria`**: Mostra exatamente quantos pacotes chegam por hora (comprovando que o fluxo de entrada é vespertino).
   * **`Permanencia_Pacotes`**: Lista todos os pacotes e aponta a tabela de **Pacotes com Maior Tempo de Permanência**, identificando se há pacotes com bipe atrasado pelo motorista.

---

## 6. Modelo de Mensagem / E-mail para Enviar à Shopee

Copie e adapte o texto abaixo para enviar ao seu consultor ou coordenador de agências da Shopee:

```text
Assunto: Contestação / Auditoria de Lead Time - Agência Shopee [Nome da Agência / ID] - Mês [Mês/Ano]

Prezada equipe Shopee SPX / Programa de Excelência,

Gostaríamos de solicitar a revisão e auditoria do indicador de Lead Time da nossa agência referente ao mês [Mês/Ano], o qual nos foi informado como superior a 14 horas.

Conforme as diretrizes do Comunicado Oficial do Programa de Excelência, realizamos a apuração detalhada de todos os pacotes de Drop-off (excluindo retiradas de compradores) confrontando com os horários oficiais homologados de nossa operação:
- Segunda a Sexta: [08:00 às 19:30 / 20:00]
- Sábado: [09:00 às 15:00]
- Domingos: Fechado (período não útil)

Identificamos os seguintes pontos que justificam a divergência:

1. Cadastro de Horário no Sistema Shopee:
Solicitamos a verificação de como a jornada da nossa agência está cadastrada no sistema de cálculo da Shopee. Caso não esteja parametrizado o desconto exato do período noturno (12 horas diárias fechado) e do domingo, o cálculo estará incorrendo em tempo corrido (24h), o que distorce a apuração.

2. Horário da Coleta vs. Curva de Chegada:
Nosso maior volume de postagens de vendedores ocorre no período da tarde (entre 14h e 19h). Como a coleta do caminhão tem ocorrido [inserir horário, ex: às 11h30 da manhã], os pacotes recebidos à tarde necessariamente aguardam a coleta do dia seguinte, acumulando horas úteis da tarde anterior somadas à manhã seguinte. Solicitamos o ajuste da janela de coleta para o final do expediente (após as 17h30) para maximizar o Sameday e reduzir o Lead Time para menos de 4 horas.

3. Auditoria de Bipes da Coleta:
Em nossa auditoria interna (anexa), identificamos pacotes que foram entregues ao motorista no dia da coleta, porém o bipe de saída no sistema SPX só foi registrado com atraso no Centro de Distribuição (HUB), inflando artificialmente o tempo médio da agência.

Segue em anexo a planilha detalhada com a apuração pacote a pacote, médias semanais e curva horária para validação e retificação de nossa pontuação.

Ficamos à disposição para os devidos alinhamentos operacionais.

Atenciosamente,
[Seu Nome / Razão Social da Agência]
[ID da Agência / Telefone]
```

---
*Documento gerado pelo sistema Shopee Agency Pro.*
