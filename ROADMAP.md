# Estado atual e próximos marcos do Modo Carreira

O projeto já tem uma fatia jogável do modo carreira, mas não representa ainda
uma simulação completa do futebol brasileiro. Resultados, níveis, relações,
finanças sem fonte, mercado e regras aproximadas devem ser identificados como
simulados/estimados; dados de provedores dependem da licença configurada.

1. **Dados A–C:** o importador Sportmonks para temporadas, clubes, elencos e
   fixtures das Séries A, B e C está implementado, com IDs estáveis e
   proveniência. Ainda é necessário configurar acesso e confirmar cobertura e
   direitos de uso antes de disponibilizar dados no produto.
2. **Relógio e calendário:** avanço diário transacional/idempotente, agenda
   persistente, linha do tempo e fixtures importados vinculados ao save estão
   implementados. A continuidade entre temporadas e a mudança de divisão ainda
   não estão implementadas.
3. **Partidas e economia:** partidas continuam simuladas, reproduzíveis por seed
   e sem calibração técnica. Com elencos completos, onze jogadores por equipe
   usam resistência individual e condição persistente: partidas geram fadiga e
   dias livres recuperam energia; o motor simula até três substituições por
   equipe. Em saves com elenco importado, o usuário escolhe e salva 11 titulares
   para as próximas partidas; atletas que não estiverem mais ativos são
   substituídos automaticamente na escalação. Ratings só são aceitos como
   verificados com
   valor 1–100, origem REAL, confiança mínima de 0,9 e proveniência/licença
   datada; sem fonte elegível, a resistência é gerada e identificada como
   simulada. O plano tático permite 20 formações comuns (4-4-2, 4-3-3,
   4-2-3-1, 4-1-4-1, 4-4-1-1, 4-5-1, 4-1-2-1-2, 4-2-2-2, 4-3-1-2,
   4-3-2-1, 4-2-4, 3-5-2, 3-4-3, 3-4-2-1, 3-4-1-2, 3-3-1-3, 3-6-1,
   5-3-2, 5-4-1 e 5-2-3) e 15 estilos, incluindo posse, tiki-taka,
   gegenpressing, bloco defensivo, jogo direto, transições rápidas e jogo de
   posição. A forma selecionada altera controle, criação, proteção defensiva
   estimada e desgaste na simulação; parâmetros não calibrados. A escolha é
   persistida em cada save e saves existentes recebem migração compatível.
   Ainda não há partida interativa pausável nem ajustes táticos em tempo real.
   Funções individuais (armador, finalizador, infiltrador, contenção e
   equilibrado) têm adequação calculada por ratings técnicos verificados quando
   disponíveis; os demais atributos são simulados por save/jogador e rotulados.
   Efeitos das funções ainda não são calibrados. Perfis ocultos determinísticos
   ajustam atributos usados em campo (por exemplo, pênaltis para Neymar e chutes
   de longe para Cristiano Ronaldo); não são mostrados como ratings reais. Cada
   atleta sem perfil nominal recebe uma especialização simulada. Força,
   equilíbrio, velocidade, drible, finalização, pênaltis e chute de longe
   influenciam o desempenho contextual; gramado pesado/chuvoso favorece perfil
   físico, enquanto campo bom valoriza velocidade e drible. Pênaltis são
   eventos raros com cobrador selecionado pelo atributo oculto. Efeitos são
   simulados e não calibrados. Condições de chuva, vento,
   calor e gramado bom/irregular/pesado são sorteadas deterministicamente por
   jogo, identificadas como simuladas e afetam chance de finalização e esforço;
   parâmetros não calibrados e sem dados meteorológicos/condição real do campo.
   Partidas podem gerar lesões simuladas de forma determinística segundo carga,
   fadiga e esforço. Lesões musculares afastam o atleta por 7–35 dias; LCA por
   180–360 dias e pode reduzir ratings técnicos em 5–18%, persistindo após a
   recuperação (acumulado até 30%). Lesionados não podem ser escalados nem
   disputar amistosos; retorno é aplicado pelo relógio da carreira. Risco e
   sequelas são provisórios, não calibrados com dados médicos e não alteram
   ratings de origem nem um overall real.
   O ritmo competitivo é persistido por atleta: longos períodos sem minutos
   reduzem gradualmente a condição de jogo até um piso, enquanto participações
   recuperam o ritmo. O efeito é moderado e simulado. Após lesões, a volta é
   gradual, com limite progressivo de minutos e redução técnica temporária; o
   afastamento médico e a reabilitação são etapas distintas.
   Cada resultado também guarda métricas simuladas de posse, finalizações,
   chances, setores de ataque, defesa e atuações individuais. A análise
   pós-jogo é derivada desses eventos e identificada como estimativa do motor,
   não como dado real nem análise tática calibrada.
   Em saves com temporada importada, todos os jogos agendados da competição
   são simulados, não apenas os do clube controlado; com temporadas A–C
   brasileiras não ambíguas importadas para o mesmo ano, os três campeonatos
   também compartilham a simulação e exibem zonas de movimentação próprias.
   As tabelas somam resultados simulados e explicitam critérios de desempate
   provisórios.
   A tela de próximos jogos continua limitada às partidas do clube do usuário.
   Em competições nomeadas como Séries A–C, a tabela completa também exibe
   zonas estimadas de acesso e rebaixamento a partir das posições simuladas:
   na Série C, os oito primeiros avançam aos quadrangulares, sem promoção
   automática. O regulamento específico da edição não é importado; a fase final
   da Série C, a mudança efetiva de divisão, o calendário da temporada seguinte
   e a continuidade entre temporadas ainda não são processados.
   O usuário pode agendar amistosos contra clubes importados; eles simulam
   resultado e ritmo físico, sem alterar tabelas nem continuidade de técnicos.
   O Time B possui escalação independente persistida, validação contra os 11
   titulares ativos do Time A e pode disputar amistosos; público e ingresso
   podem gerar estimativa bruta informada pelo usuário, sem lançamento no
   caixa. Torneios de base e gestão/desenvolvimento juvenil ainda não existem.
   O painel financeiro importa
   receita total/recorrente, folha estimada do elenco e dívida líquida da Footy
   Cap com moeda, data, confiança e citações por campo. Caixa e orçamento
   disponível não são publicados; não são inferidos de receita ou dívida. Não
   há saldo inicial, patrocínio, salários individuais ou contratos inventados,
   nem lançamentos financeiros mensais. A cobertura financeira confirmada é de
   20 clubes da Série A; dados das Séries B/C permanecem indisponíveis.
4. **Mercado e IA esportiva dos clubes:** é possível pesquisar atletas ativos
   de outros elencos importados e salvar alvos por carreira, com proveniência.
   O painel avalia interesse de forma preliminar e explicável, com confiança
   baixa. Os 12 fatores são salário/benefícios, estrelas, vínculos com o elenco,
   treinador, projeto esportivo, oportunidade de titularidade, clube do coração,
   prestígio, competições internacionais, perspectiva de títulos, qualidade do
   elenco e momento da carreira. Perfil técnico, posição e momento do clube
   alimentam aproximações; dados financeiros publicados podem servir apenas de
   proxy para a atratividade salarial. Vínculos pessoais e afinidade com clube
   são traços simulados determinísticos, não fatos biográficos. Quando faltam
   dados de competições internacionais ou de outra categoria, o painel informa
   que o fator não foi avaliado. A avaliação não promete minutos nem trata estar
   listado como disponibilidade.
   A data final do contrato também ajusta o custo estimado de mudança quando
   conhecida; datas antigas exigem confirmação e não liberam negociação.
   Para brasileiros de 23–29 anos com nível técnico alto no modelo, a tela
   também pode sinalizar uma tendência simulada de considerar a Europa, sempre
   com confiança baixa e sem afirmar intenção real. O sinal não inicia
   negociação nem altera a avaliação doméstica enquanto a região do destino não
   for confirmada.
   Sportmonks documenta `start`/`end` no registro de elenco como início/fim do
   contrato, além de nacionalidade via `player.nationality`; agora esses campos
   são importados e exibidos com fonte/licença. Histórico de transferências
   inclui data, tipo, `amount` e estado concluído, mas `amount` não é
   documentado especificamente como taxa de transferência.
   Próximo: validar regras oficiais de janela por competição/ano e a licença
   contratada para exibição/redistribuição; obter fonte de caixa/orçamento
   disponível dos clubes brasileiros. Footy Cap publica receitas, salários de
   elenco, dívidas e outras figuras citadas, mas não caixa disponível brasileiro.
   O usuário pode propor ao clube vendedor uma contratação com parcela em
   dinheiro estimada e, opcionalmente, um atleta do próprio elenco. A resposta
   simulada considera valores, profundidade posicional e uma estimativa de
   interesse do atleta; uma proposta pode ser recusada pelo clube ou pelo
   jogador. Esse interesse não inclui oferta salarial nem comprova consentimento.
   Negócios aceitos atualizam elencos e fixtures futuros. Não há orçamento
   disponível nem salário confiável; o dinheiro proposto não é debitado.
   Empréstimos do elenco e trocas simuladas entre clubes da IA também existem.
   Só habilitar efeitos financeiros reais depois de obter
   caixa/orçamento e regras confiáveis; valores estimados não representam verba.
   Ainda faltam regras de janela por competição/ano, orçamento confiável,
   propostas salariais e consentimento informado. As decisões da IA não
   representam negociação real nem atualizam dados externos.
5. **Mundo vivo:** o usuário é o técnico do clube escolhido; nenhum treinador,
   atributo ou bônus de staff é simulado para sua equipe. Escalação e tática
   refletem suas decisões. Para os clubes da IA, qualidades táticas, ofensivas
   e físicas são simuladas e afetam controle, criação e fadiga; eventos
   identificam quem controla cada equipe. Experiência, competências,
   reputação e retrospecto dos técnicos da IA persistem por clube e avançam
   junto às partidas, de forma idempotente. Progressão e efeitos não calibrados;
   nenhum técnico real recebe capacidade atribuída. Nomeações/reação automática
   da IA: a substituição exige cinco derrotas seguidas e retrospecto geral
   negativo (mais derrotas que vitórias e empates) na passagem do técnico. Usa
   apenas resultados persistidos da simulação; forma positiva protege contra
   decisão baseada numa sequência isolada. O anterior é preservado e motivo e
   forma são registrados na linha do tempo. Regra provisória e não calibrada;
   sem penalidade financeira ou impacto na equipe do usuário. Balanços
   confiáveis por clube ainda não existem para informar decisões financeiras.
   O mundo vivo agora evolui em avanços mensais: valores de mercado simulados
   ajustam-se a nível técnico, idade quando conhecida, contrato, forma e lesão;
   fases esportivas e indicadores financeiros simulados reagem aos resultados.
   Em temporadas importadas com pelo menos 12 clubes, jovens fictícios podem
   surgir anualmente fora do clube controlado e a IA pode realizar até uma
   transferência estimada por janela (janeiro/julho), sem contratar atletas do
   usuário nem creditar taxas ao caixa. Técnicos simulados também podem mudar
   para clubes em crise conforme ambição/lealdade; traços afetam suas escalações
   e decisões. Notícias e histórico ficam persistidos por save; o painel
   identifica conteúdo simulado e usa modelos do arquivo `mundovivo` quando há
   um modelo correspondente. Janelas são aproximações, não regulamentos
   confirmados; transferências não são propostas/negócios do jogador e não
   atualizam temporadas futuras ainda. Os traços de 15 características são
   exibidos nos perfis da IA, mas não calibrados.
   A primeira fatia da base persiste cinco prospectos simulados por safra e
   permite observar até dois por save, com relatório incerto após 14 dias.
   Talentos de potencial alto são raros e determinísticos por carreira; o
   potencial real fica oculto e não garante evolução. Jovens reais só aparecem
   quando a data de nascimento foi importada com origem REAL; isso não prova
   inscrição formal numa categoria. Ainda faltam desenvolvimento, promoção,
   inscrição em torneios de base, gestão independente de equipes e categorias
   reservas. Jogadores com idade de fonte REAL a partir de 35 anos podem se
   aposentar voluntariamente; partidas simuladas alimentam jogos, gols,
   retrospecto e competições no legado. Reação da torcida e prospecto eventual
   são simulados; o prospecto não implica parentesco. A classificação agora
   apresenta prêmios estimados por posição (base 2025, ajuste modelado anual de
   2,5%) e projeções de vaga: Série A para Libertadores e Série B para acesso/
   rebaixamento; campeã da Libertadores e da Champions recebem projeções para a
   Copa Intercontinental, e títulos continentais projetam vaga no próximo
   Mundial de Clubes. Tudo é `ESTIMATED`, com baixa confiança, sujeito às vagas
   e ao regulamento da edição; não é pagamento oficial nem altera caixa. Fases
   eliminatórias, calendário de outros torneios, classificação completa com
   vagas extras por copas e transferência desse prêmio para um orçamento de
   carreira ainda não existem. Próximo: importar regras e fixtures por edição,
   modelar brackets e continuidade entre temporadas; calibrar lesões e sequelas,
   validar janelas, consentimento e finanças antes de qualquer negócio.
   O arquivo `mundovivo` também alimenta notícias simuladas de empresários
   oferecendo atletas; essas mensagens não confirmam disponibilidade e não
   iniciam negociação. O clube pode registrar empréstimos de atletas do elenco
   a clubes importados, receber relatórios mensais baseados nas estatísticas da
   simulação e escolher manter, pedir retorno, planejar integração ou registrar
   venda definitiva. Retorno automático ocorre após o prazo. Não há taxa,
   divisão salarial nem confirmação de cláusulas contratuais.
   A IA pode simular trocas diretas entre clubes com base em necessidade
   posicional, nível estimado e preferência simulada. O equilíbrio financeiro
   exibido é apenas estimativa, sem alteração de caixa; ainda não há propostas
   de troca feitas pelo usuário. Ao fim de cada competição concluída, são
   registrados prêmios simulados de melhor jogador, goleiro, defensor,
   meio-campista, atacante, revelação, artilheiro, líder de assistências,
   seleção da temporada e melhor treinador. A seleção usa formação estimada
   4-3-3, nota média, gols e assistências; o treinador é avaliado por pontos
   por partida na competição. Categorias por posição dependem de a fonte trazer
   uma posição compatível.
6. **Interface, calibração e entrega:** a aplicação integra painéis de carreira,
   mercado, escalação, partida, finanças e mundo vivo numa interface responsiva
   com identidade visual consistente. O painel de interesse exibe os 12 fatores,
   sua origem (simulada/estimada/indisponível) e limitações. Ainda faltam
   calibração de simulação, testes de aceitação de ponta a ponta e validação
   visual em navegador nas telas e larguras suportadas.

## Lacunas prioritárias identificadas na revisão

- A classificação identifica as zonas da liga: na Série C apenas os oito
  primeiros avançam aos quadrangulares (a promoção depende da fase final
  ainda não simulada). A mudança efetiva de divisão e a transição completa
  entre temporadas ainda não são processadas; fases eliminatórias e brackets
  das copas brasileiras também não estão completos.
- A partida continua sendo uma simulação por resultado, sem controle pausável
  ou ordens táticas em tempo real. Estatísticas e análises pós-jogo são
  estimativas do motor, não telemetria de uma partida real.
- O caixa transferível, salários individuais e contratos financeiros não têm
  fonte confiável. Propostas aceitas movem atletas, mas o dinheiro não é
  debitado e não há oferta salarial vinculada.
- Transferências, técnicos, jovens e afinidades da IA são simulados e não
  alteram dados reais de clubes. Promoção de jovens, categorias de base
  competitivas e histórico completo de temporadas permanecem incompletos.
- A interface tem estrutura responsiva e acessível por teclado; a auditoria de
  código não substitui uma revisão visual executada em navegador/dispositivos.

**Aceite para a IA esportiva:** com treinador fraco versus forte, perfil ofensivo
e controle da equipe mudam e o efeito aparece nos dados da partida, sem
predeterminar placar. Trocar treinador ou negociar jogadores deverá futuramente
alterar elenco, tática, finanças e resultados usando eventos persistentes.
O efeito é explicado por fatores observáveis — não roteirizado nem garantido.

## Importação Sportmonks

Execute `python import_sportmonks.py --year 2026` com
`SPORTMONKS_API_TOKEN`, `SPORTMONKS_BRAZIL_COUNTRY_ID` e
`SPORTMONKS_DATA_LICENSE` configurados no ambiente. O processo só publica as
temporadas se encontrar A, B e C sem ambiguidade e importar clubes e elencos;
uma falha deixa os dados ocultos e permite nova tentativa. A cobertura da Série
C e os direitos de uso precisam ser confirmados com o provedor antes de importar.
Configure o token somente como segredo do ambiente; nunca o cole em arquivos,
commits ou conversas. Acesso à API no plano gratuito não concede automaticamente
direito de redistribuir os dados no site.
As páginas da API documentam `nationality_id`, `date_of_birth` e os campos
`start`/`end` dos registros de elenco como datas contratuais. A importação agora
guarda nacionalidade e datas de contrato quando fornecidas, ligadas à fonte e à
licença configurada. Preencher `SPORTMONKS_DATA_LICENSE` não comprova por si só
direito de redistribuição; o plano atual começa em €29/mês para até cinco ligas
e a página de preços consultada não concede explicitamente esses direitos.
Confirmar a permissão comercial/de exibição com o provedor antes da publicação.
O calendário importa apenas data e participantes das partidas, não placares
reais. Os resultados da carreira são simulados pelo motor de partidas e não
devem ser apresentados como resultados reais.

## Fontes alternativas verificadas em 2026-12-19

### Mercado e contratos

- [Sportmonks — Team Squad](https://docs.sportmonks.com/v3/endpoints-and-entities/endpoints/team-squads/get-team-squad-by-team-id.md):
  `start`/`end` são documentados como início/fim do contrato. `end: null`
  permanece "término não informado"; não é tratado como contrato sem prazo.
- [Sportmonks — Player](https://docs.sportmonks.com/v3/endpoints-and-entities/entities/team-player-squad-coach-and-referee.md):
  documenta `nationality_id` e `date_of_birth`; include aninhado
  `player.nationality` devolve a relação de nacionalidade.
- [Sportmonks — Transfers](https://docs.sportmonks.com/v3/endpoints-and-entities/entities/other.md):
  registra data, tipo, `amount` e `completed`; a documentação não define
  `amount` especificamente como taxa nem fornece contrato vigente.
- [Sportmonks — planos](https://www.sportmonks.com/football-api/plans-pricing/):
  Starter publicado a €29/mês para cinco ligas. A página lista acesso a dados
  profissionais, mas não esclarece licença para redistribuição em produto.
  Confirmar a permissão diretamente com o provedor.

Janelas da CBF variam por temporada/competição. A pesquisa não confirmou um
documento oficial acessível para as datas aplicáveis; nenhuma data será
presumida ou hardcoded. Validar o RGC/calendário oficial de cada edição antes
de habilitar negociações.

### Footy Cap — dados financeiros

O feed é reutilizável gratuitamente, inclusive em projeto comercial, com link
visível para Footy Cap e manutenção das fontes originais citadas. Atualize o
snapshot brasileiro com `python update_footycap_finances.py`. A importação
guarda receita total e recorrente, salários do elenco, salários auditados
quando disponíveis e dívida líquida. Valores nulos permanecem indisponíveis;
moeda, data, nível de confiança e fonte original são exibidos no painel.
O feed descreve receitas, salários de elenco, dívida e outras figuras citadas.
Campos `available` observados incluem alocações/GAM da MLS, não caixa livre dos
clubes brasileiros. O snapshot brasileiro cobre 20 clubes da Série A, não as
Séries B/C. Caixa e orçamento livre não são calculados desses campos.

- [football-data.org](https://www.football-data.org/pricing) tem plano grátis
  com 12 competições, incluindo a Série A brasileira, mas sem elencos; squads e
  escalações aparecem no plano de €29/mês. A lista grátis não inclui Série B
  nem C ([cobertura](https://www.football-data.org/coverage)).
- [TheSportsDB](https://www.thesportsdb.com/documentation) documenta busca e
  elenco de jogadores via API gratuita, com limites; os termos restringem a
  modalidade grátis a desenvolvimento/testes e exigem plano pago para uso
  comercial/publicação em lojas. A cobertura brasileira A–C não está garantida
  e não encontrei campo de overall documentado
  ([planos](https://www.thesportsdb.com/pricing),
  [termos](https://www.thesportsdb.com/docs_terms_of_use.php)).
- [Wikidata](https://www.wikidata.org/wiki/Wikidata:Licensing) publica dados
  estruturados sob CC0 e pode ajudar com identidade/biografia; afiliação a
  clubes é incompleta e não é uma fonte de ratings esportivos.
- [OpenLigaDB](https://www.openligadb.de/lizenz) oferece dados comunitários sob
  ODbL, sobretudo resultados/competições; cobertura e atualização variam, sem
  ratings ou elencos completos confirmados para o Brasil.
- [Sportmonks](https://www.sportmonks.com/football-api/plans-pricing/) inclui
  dados de elencos e estatísticas de jogadores, mas o preço publicado começa em
  €29/mês; o trial de 14 dias não é uma fonte grátis permanente. A cobertura
  A–C e os direitos de redistribuição precisam de confirmação contratual.

**Conclusão:** não foi encontrada uma fonte gratuita, aberta e licenciada que
garanta elencos completos das Séries A–C e ratings overall. Preferir estatísticas
observadas com proveniência; ratings overall ficam ausentes ou simulados até
haver fonte e licença adequadas. Dados explicitamente sem licença não serão
importados nem tratados como ratings verificados.
