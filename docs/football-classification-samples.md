# Mẫu bài để duyệt phân loại cluster bóng đá

Nguồn: `football_items` 10 ngày gần nhất, 3494 bài. Phân loại theo spec mục 4.4 (khóa trận = hai đội trong tiêu đề, ±1 ngày; khóa câu chuyện = người + loại `transfer`/`staff`, ≤ 96 giờ). Cột `loại` là loại sự kiện bộ trích đoán (other / result / preview / transfer / staff).

## A. Cluster TRẬN (cặp đội + ngày)

### liverpool vs man-utd: 28 bài, 5 ngôn ngữ (de,en,es,fr,nl), 10 nguồn; loại {'other': 13, 'staff': 10, 'result': 3, 'transfer': 2}

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| de | sport_bild | 21/11 18:11 | other | liverpool, man-utd | - | Premier League am Sonntag - So sehen Sie Liverpool – Manchester United live im TV |
| fr | lequipe | 22/11 17:02 | other | liverpool, man-utd | pochettino | Premier quart d'heure cauchemardesque pour les débuts de Pochettino avec Manchester United à Liverpool |
| en | bbc_sport | 22/11 17:55 | staff | liverpool, man-utd | - | The red card that changed Liverpool-Man Utd: correct call? |
| en | football365 | 22/11 18:17 | staff | liverpool, man-utd | pochettino | Man Utd suffer humiliation against Liverpool after ‘worst possible’ start for Pochettino |
| es | mundo_deportivo | 22/11 18:20 | result | liverpool, man-utd | manchester | Liverpool 4 - 0 Manchester United, en directo: resultado, resumen y goles / Premier League |
| fr | foot_mercato | 22/11 18:23 | other | liverpool, man-utd | pochettino | Premier League : Liverpool écrase Manchester United pour la première de Pochettino |
| fr | lequipe | 22/11 18:23 | other | liverpool, man-utd | pochettino | Lourde défaite à Liverpool pour la première de Pochettino avec Manchester United |
| en | bbc_sport | 22/11 18:28 | other | liverpool, man-utd | ngumoha, yoro | Yoro sees red as Ngumoha shines - Liverpool v Man Utd player ratings |
| en | guardian | 22/11 18:35 | other | liverpool, man-utd | manchester, pochettino, yoro | Liverpool hand Pochettino nightmare Manchester United start after Yoro sees red |
| en | football365 | 22/11 18:36 | staff | liverpool, man-utd | ngumoha, pochettino | Pochettino’s Man Utd era gets off to disastrous start as Liverpool and Ngumoha run riot |
| en | football365 | 22/11 20:35 | result | liverpool, man-utd | neville, ngumoha, poch | 16 Conclusions from Liverpool 4-0 Man Utd: Poch, Ngumoha, Wirtz, Yoro, De Ligt, Neville, six pints |
| en | espn | 22/11 21:58 | other | liverpool, man-utd | pochettino | Mauricio Pochettino gets reality check as Liverpool ruin his Man United debut |
| … | | | | | | còn 16 bài |

### psg vs roma: 28 bài, 4 ngôn ngữ (en,es,fr,it), 9 nguồn; loại {'other': 14, 'preview': 3, 'staff': 6, 'transfer': 2, 'result': 3}

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| fr | foot_mercato | 23/11 13:06 | other | psg, roma | - | PSG - AS Roma classé match à risque d’hooliganisme |
| fr | foot_mercato | 23/11 15:54 | preview | psg, roma | balerdi | AS Roma : Leonardo Balerdi très incertain pour ses retrouvailles avec le PSG |
| it | tuttomercatoweb | 23/11 17:22 | staff | psg, roma | rensch | Roma, Rensch si ferma di nuovo: problema al flessore, il PSG è a serio rischio |
| it | corriere_dello_sport | 24/11 06:23 | other | psg, roma | gasperini, kone | Il derby di Koné tra Roma e Psg: non ha mai affrontato la squadra per cui tifa, ma con Gasperini… |
| it | gazzetta | 24/11 07:47 | other | psg, roma | florenzi | Florenzi: "Col Psg la Roma non avrà paura. Scudetto? Se esce dalla Champions è più facile" |
| fr | rmc_sport | 24/11 09:30 | other | psg, roma | - | Streaming PSG - AS Roma : comment suivre le match de Ligue des Champions en direct ce mercredi ? |
| fr | lequipe | 24/11 10:00 | other | psg, roma | enrique, florenzi, gasperini | Alessandro Florenzi, ancien du PSG et de l'AS Rome avant le match de Ligue des champions entre les deux équipe |
| fr | rmc_sport | 24/11 10:08 | other | psg, roma | - | DIRECT. PSG-AS Roma J-1: suivez en live toutes les infos et conférences de presse avant le match de Ligue des  |
| it | corriere_dello_sport | 24/11 10:54 | staff | psg, roma | jordan | Il Psg contro la Roma sceglie la maglia Jordan che fa impazzire i tifosi: tra calcio e marketing, i motivi del |
| it | calciomercato | 24/11 12:17 | preview | psg, roma | - | PSG-Roma, dove vederla in tv e streaming: canale, orario, formazioni |
| it | tuttomercatoweb | 24/11 12:42 | staff | psg, roma | enrique, hakimi | PSG, Luis Enrique avverte: "La Roma gioca senza paura". Hakimi pensa agli infortunati |
| it | tuttomercatoweb | 24/11 13:11 | staff | psg, roma | enrique, malen | PSG, Luis Enrique: "La Roma ha un'identità chiara, Malen ha numeri incredibili" |
| … | | | | | | còn 16 bài |

### man-city vs napoli: 25 bài, 4 ngôn ngữ (en,es,fr,it), 11 nguồn; loại {'other': 8, 'preview': 10, 'staff': 6, 'transfer': 1}

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| en | football_italia | 22/11 17:56 | other | man-city, napoli | - | Napoli discover referee for Manchester City trip in the Champions League |
| it | calciomercato | 23/11 07:57 | preview | man-city, napoli | - | Guarda Manchester City contro Napoli in diretta oggi: chi trasmette la partita in TV e in live streaming? |
| it | tuttomercatoweb | 23/11 12:29 | preview | man-city, napoli | maresca | Man City, Maresca: "In primavera contatti con un club italiano, ma non col Napoli" |
| en | football_italia | 23/11 12:31 | staff | man-city, napoli | vergara | Napoli visit Man City without 11 players as Vergara faces lengthy layoff |
| en | football_italia | 23/11 13:17 | preview | man-city, napoli | italian, maresca | Maresca: Man City need one thing against Napoli, I ‘still follow’ my favourite Italian club |
| it | tuttomercatoweb | 23/11 14:05 | staff | man-city, napoli | allegri, neres | Domani Manchester City-Napoli, i convocati di Allegri: uomini contati in difesa, torna David Neres |
| it | tuttomercatoweb | 23/11 18:46 | preview | man-city, napoli | allegri | Napoli, a breve Allegri in conferenza stampa alla vigilia del Manchester City |
| en | football_italia | 23/11 19:59 | other | man-city, napoli | bruyne | De Bruyne hits back at Napoli exit rumours and comments on Man City guilty verdict |
| it | tuttomercatoweb | 23/11 20:00 | other | man-city, napoli | - | Pronostico Manchester City-Napoli, azzurri a caccia di una vittoria che manca dal 2011 |
| it | tuttomercatoweb | 23/11 20:15 | other | man-city, napoli | allegri, maresca | La rivoluzione con Maresca, i problemi di Allegri: Man City-Napoli, due squadre da ritrovare |
| fr | foot_mercato | 23/11 20:23 | other | man-city, napoli | allegri, maresca | Manchester City : Maresca prend la défense d’Allegri et craint le Napoli |
| en | football_italia | 23/11 20:31 | staff | man-city, napoli | allegri | Allegri: ‘Losing to Man City won’t be decisive for Napoli, club making assessments’ |
| … | | | | | | còn 13 bài |

### psv vs real-madrid: 19 bài, 4 ngôn ngữ (es,fr,it,nl), 9 nguồn; loại {'other': 11, 'staff': 2, 'preview': 5, 'result': 1}

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| nl | voetbal_international | 23/11 12:00 | other | psv, real-madrid | dumfries | Dumfries ontbreekt richting weerzien met PSV op training Real Madrid |
| fr | lequipe | 23/11 12:38 | staff | psv, real-madrid | endrick | Touché à l'adducteur gauche, Endrick devrait être forfait pour le match de Ligue des champions du Real Madrid  |
| fr | foot_mercato | 23/11 15:06 | other | psv, real-madrid | - | Ligue des Champions : le groupe du Real Madrid face au PSV dévoilé |
| es | as | 23/11 21:47 | preview | psv, real-madrid | - | Alineación posible del Real Madrid contra el PSV Eindhoven en Champions League |
| fr | rmc_sport | 24/11 05:20 | other | psv, real-madrid | - | Real Madrid - PSV : sur quelle chaîne TV et à quelle heure regarder le match de Ligue des Champions en direct  |
| es | mundo_deportivo | 24/11 06:02 | other | psv, real-madrid | - | El Real Madrid quiere aumentar su pleno ante el PSV |
| nl | voetbal_international | 24/11 06:17 | other | psv, real-madrid | ziggo | Champions League-duel Real Madrid-PSV niet op Ziggo Sport 1: zo kijk je gratis |
| es | marca | 24/11 06:21 | other | psv, real-madrid | vinicius | Real Madrid - PSV / Vinicius agiganta el miedo escénico: "Necesitamos su mejor versión" |
| es | mundo_deportivo | 24/11 07:00 | preview | psv, real-madrid | - | El once probable del Real Madrid ante el PSV |
| fr | lequipe | 24/11 07:00 | other | psv, real-madrid | - | À quelle heure et sur quelle chaîne voir Real Madrid - PSV Eindhoven en Ligue des champions ? |
| nl | voetbal_international | 24/11 07:21 | other | psv, real-madrid | spaan, spaanse | Spaanse media: Real Madrid op volle sterkte tegen PSV |
| es | marca | 24/11 07:32 | other | psv, real-madrid | - | Real Madrid - PSV: horario y dónde ver hoy en TV el partido de Champions League |
| … | | | | | | còn 7 bài |

### bayern vs lille: 10 bài, 4 ngôn ngữ (de,en,es,fr), 6 nguồn; loại {'other': 6, 'result': 2, 'staff': 2}

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| fr | lequipe | 23/11 17:11 | other | bayern, lille | ueda | Pour le choc face au Bayern Munich en Ligue des champions mercredi, un retour d'Ayase Ueda en pointe avec le L |
| de | sport_bild | 24/11 13:11 | other | bayern, lille | - | Champions League am Mittwoch - So sehen Sie OSC Lille – FC Bayern live im TV und Stream |
| fr | lequipe | 24/11 13:31 | other | bayern, lille | ancelotti | Davide Ancelotti, entraîneur de Lille, à propos d'un Bayern Munich affaibli en Ligue des champions : « C'est d |
| fr | rmc_sport | 24/11 15:35 | other | bayern, lille | kane, olise | Ligue des champions: Kane, Olise... le Bayern avec un secteur offensif déplumé à Lille |
| es | marca | 25/11 22:02 | result | bayern, lille | - | Lille 2-1 Bayern / Resumen |
| fr | foot_mercato | 25/11 22:36 | staff | bayern, lille | - | Lille rêve maintenant d’une qualification insensée après son exploit contre le Bayern Munich ! |
| de | sport_bild | 25/11 23:08 | result | bayern, lille | live-ticker, nachlesen, sieg | Lille – FC Bayern im LIVE-Ticker zum Nachlesen - 1:2! Bayern verspielt Sieg in nur drei Minuten! |
| de | sport_bild | 26/11 07:07 | other | bayern, lille | bier, larm, musik | Bayern verliert in Lille - „Statt bayerischer Musik und Bier herrscht nur noch Lärm und Unmut“ |
| fr | lequipe | 26/11 14:50 | other | bayern, lille | - | Les notes de Lille-Bayern |
| en | guardian | 26/11 15:00 | staff | bayern, lille | bruyne’s | Champions League review: Lille monster Bayern, De Bruyne’s sad return and more United chaos |

### arsenal vs dortmund: 9 bài, 4 ngôn ngữ (de,en,es,fr), 7 nguồn; loại {'staff': 2, 'other': 6, 'transfer': 1}

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| en | football365 | 23/11 14:22 | staff | arsenal, dortmund | arteta, raya | Arsenal: Arteta gives shock Raya injury update as the goalkeeper is ruled out of Dortmund clash |
| de | sport_bild | 23/11 18:18 | other | arsenal, dortmund | kurios-szene, reporter-handy | Kurios-Szene vor BVB-Kracher - Arsenal-Trainer geht ans Reporter-Handy |
| de | sport_bild | 23/11 20:51 | other | arsenal, dortmund | guirassy-update, kovac | BVB-Star fit gegen Arsenal? - Kovac gibt Guirassy-Update |
| fr | rmc_sport | 24/11 05:00 | other | arsenal, dortmund | - | Arsenal - Dortmund : à quelle heure et sur quelle chaîne suivre le match de Ligue des Champions en direct ? |
| es | mundo_deportivo | 24/11 06:00 | staff | arsenal, dortmund | kepa, raya | Arsenal-Borussia Dortmund, sin David Raya y con Kepa |
| de | sport_bild | 24/11 07:24 | other | arsenal, dortmund | - | Champions League heute - So sehen Sie Arsenal gegen Dortmund GRATIS im TV |
| fr | lequipe | 24/11 07:25 | other | arsenal, dortmund | - | À quelle heure et sur quelle chaîne voir Arsenal - Borussia Dortmund en Ligue des champions ? |
| en | guardian | 24/11 08:00 | transfer | arsenal, dortmund | nwaneri | Nwaneri at risk of becoming Arsenal’s forgotten teenager on return with Dortmund |
| en | transfermarkt | 24/11 10:36 | other | arsenal, dortmund | mvp | Haaland MVP: Arsenal vs Borussia Dortmund all-time most valuable XI |

### man-utd vs real-madrid: 2 bài, 2 ngôn ngữ (en,es), 2 nguồn; loại {'transfer': 2}

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| en | football365 | 22/11 15:21 | transfer | man-utd, real-madrid | pochettino | Huge Man Utd transfer boost as top Pochettino target ‘doubts’ move to Real Madrid |
| es | estadio_deportivo | 22/11 16:04 | transfer | man-utd, real-madrid | gabriel | Tremendo enfado en el Manchester United por el fichaje de JJ Gabriel por el Real Madrid: "Es una broma" |

### man-city vs tottenham: 3 bài, 2 ngôn ngữ (en,fr), 3 nguồn; loại {'transfer': 1, 'other': 2}

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| en | guardian | 22/11 14:59 | transfer | man-city, tottenham | city’s, naz’s, vinberg | Manchester City’s WSL title bid hit by Spurs after Vinberg and Naz’s late double |
| en | bbc_sport | 22/11 16:25 | other | man-city, tottenham | european | Spurs 'a match for anyone' as win at Man City boosts European hopes |
| fr | lequipe | 22/11 17:22 | other | man-city, tottenham | - | Manchester City tombe face à Tottenham lors de la 11e journée de  Women's Super League |

### juventus vs milan: 6 bài, 1 ngôn ngữ (it), 2 nguồn; loại {'other': 4, 'preview': 1, 'transfer': 1}

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| it | tuttomercatoweb | 23/11 09:07 | other | juventus, milan | mauro | Mauro: "Juve, non hai un gioco da Champions. Milan da titolo? Solo se esce dall'Europa League" |
| it | tuttomercatoweb | 23/11 14:15 | other | juventus, milan | fernandes, manchester | Bruno Fernandes apre all'addio a Manchester. Milan e Juventus dovranno aspettare giugno |
| it | corriere_dello_sport | 24/11 10:21 | other | juventus, milan | olympiakos, omonia | Europa League, il Milan fa visita all'Olympiakos e la Juve aspetta l'Omonia: ecco gli arbitri |
| it | tuttomercatoweb | 24/11 11:49 | preview | juventus, milan | barrott, kavanagh | Europa League: l'inglese Kavanagh arbitra Olympiacos-Milan, Barrott per Juve-Omonia |
| it | tuttomercatoweb | 24/11 12:00 | transfer | juventus, milan | krosche, mateta | Krosche-Milan, documenti scambiati. Mateta nella lista della Juve: le top news delle 13 |
| it | tuttomercatoweb | 24/11 12:11 | other | juventus, milan | balde, barcellona | Baldé nome buono per Juventus e Milan, Premier permettendo. L'agente ha già incontrato il Barcellona |

## B. Cluster CÂU CHUYỆN (người + loại)

### musiala / staff: 8 bài, 5 ngôn ngữ (de,en,es,fr,it), 6 nguồn

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| fr | rmc_sport | 23/11 07:50 | staff | bayern | musiala | "L'argent y prime sur l'individu. C'est inadmissible!" la direction du Bayern se fait toujours torpiller sur l |
| es | mundo_deportivo | 23/11 08:39 | staff | - | musiala | Musiala y su agente podrían haber ocultado información sobre su estado de salud |
| en | guardian | 23/11 12:08 | staff | bayern | musiala | Jamal Musiala controversy the nadir of Bayern Munich’s turbulent week |
| it | tuttomercatoweb | 23/11 13:27 | staff | bayern | franz, musiala | "Quel che sta facendo il Bayern a Musiala è spregevole, rasenta la molestia". Che accusa di Franz |
| it | tuttomercatoweb | 23/11 18:42 | staff | bayern | musiala | Il caso Musiala e l'emergenza infortuni: al Bayern non c'è pace in questo periodo |
| es | mundo_deportivo | 24/11 06:00 | staff | - | musiala | El drama de Musiala y la deshumanización del fútbol |
| en | football365 | 26/11 07:01 | staff | bayern | kimmich, musiala, rummenigge | Kimmich rips into Bayern chief Rummenigge over ‘incomprehensible’ Musiala comments |
| de | sport_bild | 26/11 10:21 | staff | bayern | aussage, kimmic, kimmich | Klare Aussage gegen die Bayern-Bosse - Kimmich: Unverständnis für Musiala-Umgang |

### enrique / staff: 9 bài, 4 ngôn ngữ (en,es,fr,it), 7 nguồn

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| es | mundo_deportivo | 23/11 10:10 | staff | villarreal | enrique | Luis Enrique podría 'tocar' al Villarreal |
| en | guardian | 23/11 14:19 | staff | psg | enrique, europe, kvaratskhelia | PSG had the best attack in Europe but Doué and Kvaratskhelia injuries will test Luis Enrique |
| es | mundo_deportivo | 23/11 20:45 | staff | - | dembele, enrique | La decisión de Luis Enrique sobre Dembélé |
| fr | rmc_sport | 24/11 12:56 | staff | psg | enrique | PSG : Pour pallier les blessures ? "On ne va pas signer un joueur pour six mois", explique Luis Enrique |
| es | as | 24/11 12:56 | staff | - | enrique | Luis Enrique evita excusas: “¿Pensáis que vamos a llorar o quejarnos por las lesiones?" |
| it | corriere_dello_sport | 24/11 12:59 | staff | roma | enrique, gasperini, totti | Luis Enrique prima della Roma: "Gasperini un innovatore". Poi svela cosa è successo con Totti e risponde a ton |
| fr | lequipe | 24/11 13:24 | staff | psg | enrique, kvaratskhelia | Luis Enrique avant PSG-AS Rome sur les graves blessures de Khvitcha Kvaratskhelia et Désiré Doué  : « On va se |
| fr | rmc_sport | 24/11 13:59 | staff | psg | enrique, kvaratskhelia | PSG: recruter pour pallier les blessures de Doué et Kvaratskhelia? La réponse ferme de Luis Enrique |
| fr | foot_mercato | 26/11 00:16 | staff | psg | enrique | PSG : Luis Enrique veut éviter des rechutes de blessures |

### arteta / staff: 7 bài, 4 ngôn ngữ (en,es,it,nl), 6 nguồn

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| en | guardian | 21/11 21:48 | staff | - | arteta, david, raya | ‘Obviously it’s not good’: Arteta sweating over David Raya’s fitness after injury |
| en | sky_sports | 23/11 14:00 | staff | - | arteta, raya | Raya injury 'not too serious' says relieved Arteta |
| en | espn | 23/11 15:08 | staff | arsenal | arteta, raya | Raya won't require surgery, Arsenal's Mikel Arteta confirms |
| it | tuttomercatoweb | 23/11 15:26 | staff | arsenal | arteta, nwaneri, raya | Arsenal, Arteta: "Per Raya niente di grave. Nwaneri ha la mentalità per emergere ad alto livello" |
| es | mundo_deportivo | 23/11 16:00 | staff | - | arteta, raya | Arteta informa sobre la lesión de David Raya |
| nl | voetbal_international | 23/11 17:13 | staff | arsenal | arteta, madueke | Arteta ziet 'veel completere speler' Madueke opbloeien bij Arsenal |
| it | tuttomercatoweb | 23/11 20:42 | staff | arsenal | arteta, raya | Arsenal, Arteta dà buone notizie su Raya. Poi risponde al telefono di un giornalista |

### alonso / staff: 6 bài, 4 ngôn ngữ (en,es,fr,it), 4 nguồn

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| en | football365 | 23/11 08:38 | staff | chelsea | alonso | Chelsea reach decision on sacking Xabi Alonso amid dressing room ‘mutiny’ rumours |
| es | mundo_deportivo | 24/11 09:59 | staff | celta | alonso | Marcos Alonso: "Lo más seguro es que mi último equipo sea el Celta" |
| it | tuttomercatoweb | 24/11 11:42 | staff | chelsea | alonso | Chelsea, Xabi Alonso resta al comando: la società non pensa all'esonero |
| en | football365 | 26/11 14:33 | staff | chelsea | alonso, fofana | Chelsea: Xabi Alonso reaches decision on Fofana sanction after ‘not right’ interview |
| it | tuttomercatoweb | 26/11 15:26 | staff | chelsea | alonso, fofana | Chelsea, Xabi Alonso e l'intervista non autorizzata di Fofana: "Si è scusato, caso chiuso" |
| fr | foot_mercato | 26/11 16:20 | staff | chelsea | alonso, fofana | Chelsea : Xabi Alonso recadre Wesley Fofana après son interview polémique |

### musiala / transfer: 5 bài, 4 ngôn ngữ (en,es,fr,it), 5 nguồn

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| fr | foot_mercato | 23/11 16:30 | transfer | - | musiala | JT Foot Mercato : la situation se complique encore autour de Musiala |
| es | marca | 26/11 05:43 | transfer | bayern | kimmich, musiala | Kimmich arremete contra el Bayern por el caso Musiala: "Absolutamente inaceptable" |
| en | guardian | 26/11 10:19 | transfer | bayern | bayern-like’, kimmich, musiala | ‘Not Bayern-like’: Joshua Kimmich fumes at club’s treatment of Jamal Musiala |
| it | calciomercato | 26/11 10:33 | transfer | bayern | kimmich, musiala | Kimmich sul caso Musiala-Bayern Monaco: "Il club è più grande dei giocatori ma non delle persone, inaccettabil |
| en | espn | 26/11 14:23 | transfer | bayern | kimmich, musiala | Kimmich slams 'not Bayern-like' treatment of Musiala amid health row |

### wirtz / transfer: 4 bài, 3 ngôn ngữ (de,en,fr), 4 nguồn

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| en | football365 | 24/11 08:25 | transfer | liverpool | wirtz | Florian Wirtz is becoming Florian Wirtz at Liverpool and we should all celebrate |
| fr | foot_mercato | 24/11 11:45 | transfer | liverpool | wirtz | Liverpool : Florian Wirtz, la revanche d’un talent à 125 millions d’euros |
| de | sport_bild | 25/11 16:35 | transfer | liverpool | wirtz | „Ich war nicht zufrieden  ...“ - Wirtz packt aus über dunkle Liverpool-Tage! |
| en | guardian | 25/11 22:04 | transfer | liverpool | brugge, isak, wirtz | Isak and Wirtz on target as resurgent Liverpool sweep aside Club Brugge |

### pochettino / staff: 12 bài, 2 ngôn ngữ (en,it), 4 nguồn

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| en | guardian | 21/11 20:00 | staff | man-utd | pochettino, wilson | Pochettino needs New Manager Bounce to break torrid Manchester United turnover / Jonathan Wilson |
| en | football365 | 22/11 13:34 | staff | man-utd | pochettino | Two things Man Utd players have noticed about Pochettino as new boss sends message |
| en | football365 | 23/11 09:17 | staff | man-utd | pochettino | Mauricio Pochettino ‘key’ as Man Utd plot sensational move for La Liga defender |
| en | football365 | 23/11 10:35 | staff | man-utd | pochettin, pochettino | Man Utd tipped to appoint one of two club legends to help Pochettino amid January warning |
| en | football365 | 23/11 13:45 | staff | man-utd | pochettino | Pochettino told ‘only way’ Man Utd can avoid relegation after ‘fraud’ Red Devils star proved ‘bad optics’ |
| en | football365 | 23/11 15:51 | staff | man-utd | fernandes, pochettino | Man Utd: Pochettino told to sell Fernandes in brutal 14-man ‘mass clear-out’ to ‘cleanse dressing room’ |
| en | football365 | 24/11 15:24 | staff | man-utd | pochettino | £43m Man Utd star tipped to be ‘first out’ under Mauricio Pochettino in brutal five-man cull |
| en | espn | 25/11 09:14 | staff | man-utd | pochettino | Man United crisis explained: How did it start? Who is to blame? Is Pochettino the answer? |
| en | football365 | 25/11 22:39 | staff | man-utd | conte, pochettino | Man United robbed, Pochettino incensed and Conte relieved to have dodged extraordinary bullet |
| en | guardian | 26/11 09:00 | staff | man-utd | pochettino | Pochettino claims officials ‘punished’ Manchester United in chaotic Sporting draw |

### kvaratskhelia / staff: 7 bài, 2 ngôn ngữ (en,fr), 3 nguồn

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| fr | rmc_sport | 22/11 19:30 | staff | psg | kvara, kvaratskhelia | PSG: "On va surmonter cette épreuve", le message encourageant de Kvaratskhelia à Désiré Doué après sa grave bl |
| en | guardian | 23/11 14:19 | staff | psg | enrique, europe, kvaratskhelia | PSG had the best attack in Europe but Doué and Kvaratskhelia injuries will test Luis Enrique |
| fr | rmc_sport | 24/11 05:11 | staff | psg | kvaratskhelia | PSG: pourquoi gagner une 3e étoile serait "miraculeux" sans Désiré Doué ni Khvicha Kvaratskhelia |
| fr | lequipe | 24/11 13:24 | staff | psg | enrique, kvaratskhelia | Luis Enrique avant PSG-AS Rome sur les graves blessures de Khvitcha Kvaratskhelia et Désiré Doué  : « On va se |
| fr | lequipe | 24/11 13:43 | staff | psg | hakimi, kvaratskhelia | Achraf Hakimi avant PSG-AS Rome sur les graves blessures de Khvitcha Kvaratskhelia et Désiré Doué : « On va le |
| fr | rmc_sport | 24/11 13:59 | staff | psg | enrique, kvaratskhelia | PSG: recruter pour pallier les blessures de Doué et Kvaratskhelia? La réponse ferme de Luis Enrique |
| fr | rmc_sport | 26/11 17:55 | staff | psg | kvaratskhelia, rothen | PSG: "ll va falloir trouver la petite pépite", Rothen milite pour un mercato actif après les blessures de Doué |

### thuram / transfer: 3 bài, 1 ngôn ngữ (it), 2 nguồn

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| it | calciomercato | 23/11 13:06 | transfer | psg | endrick, estevao, kroupi | Psg senza Kvara e Doué, si torna sul mercato a gennaio? Da Kroupi a Endrick, fino a Estevao e Thuram, nove nom |
| it | tuttomercatoweb | 24/11 06:08 | transfer | inter | thuram | Inter, distanza per il rinnovo di Marcus Thuram. Ora guadagna 6,5 milioni di euro |
| it | tuttomercatoweb | 26/11 16:41 | transfer | inter | augusto, calha, thuram | Carlos Augusto rinnova, e poi? Calha, Thuram e gli altri: Inter, il punto sui rinnovi |

## C. Bài KHÔNG vào cluster (2372/3494 bài = 67%)

Lý do: tiêu đề không có đúng hai đội, và không có (người + transfer/staff). Mẫu ngẫu nhiên có phân tầng theo loại:

### loại `other`: 2118 bài

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| it | gazzetta | 23/11 09:14 | other | inter | - | Inter, l'arte di buttarsi via: cambi e sufficienza, così è nato un "pareggio demenziale" |
| it | calciomercato | 26/11 17:16 | other | inter | - | Inter: svelato il render della nuova prima maglia della stagione 2027/2028 |
| fr | rmc_sport | 23/11 19:56 | other | - | deschamps | Didier Deschamps |
| en | bbc_sport | 22/11 21:04 | other | man-utd | monday's, toney | Man Utd plotting Toney move - Monday's gossip |
| en | transfermarkt | 23/11 09:27 | other | - | - | Top five leagues combined - Which clubs have the best and worst home records this season? |
| it | gazzetta | 26/11 08:51 | other | - | - | Tre difensori da schierare al fanta nella 13ª giornata |

### loại `preview`: 152 bài

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| it | gazzetta | 26/11 10:21 | preview | milan | amorim, frosinone | Olympiacos-Milan, le probabili formazioni: Amorim ne cambia tre rispetto al Frosinone |
| es | estadio_deportivo | 23/11 11:18 | preview | - | - | Sorteo Copa del Rey / Equipos, fechas, cruces y partidos de la segunda ronda |
| it | calciomercato | 24/11 09:30 | preview | aston-villa | - | Guarda Galatasaray-Aston Villa in diretta oggi: chi trasmette la partita in TV e in live streaming? |
| it | tuttomercatoweb | 23/11 11:25 | preview | - | atene, fabregas | Como, arriva l'AEK Atene: Fabregas presenta la sfida di domani in conferenza |
| es | mundo_deportivo | 26/11 16:45 | preview | benfica | plzen | Viktoria Plzeň - Benfica, en directo / Europa League |
| it | corriere_dello_sport | 26/11 13:30 | preview | roma | - | Champions League, qualificazione agli ottavi e ai playoff: le possibilità delle italiane secondo l'algoritmo,  |

### loại `staff`: 57 bài

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| en | guardian | 20/11 06:00 | staff | - | - | The male footballers best associated with each shirt number – the readers’ edition |
| es | estadio_deportivo | 25/11 17:19 | staff | betis | - | El Betis, harto de pagar multas, advierte a sus aficionados de cara a los próximos partidos de Champions |
| en | football365 | 24/11 14:39 | staff | chelsea | - | Chelsea star makes astonishing penalty admission as 25-year-old reveals ‘serious’ retirement plan |
| fr | rmc_sport | 23/11 06:37 | staff | - | - | "Un canular atroce", un joueur condamné pour viol a porté le brassard contre les violences faites aux femmes |
| fr | rmc_sport | 23/11 10:07 | staff | psg | - | Blessure de Désiré Doué: le PSG observe avant d’agir, mais ses pistes pour le mercato sont déjà identifiées |
| es | mundo_deportivo | 26/11 14:20 | staff | - | - | La metamorfosis de la defensa blanca en un solo año |

### loại `transfer`: 43 bài

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| es | estadio_deportivo | 25/11 16:56 | transfer | sevilla | - | Conveniente esfuerzo por Hugo Duro del Sevilla, que "quiere su cesión firmemente" |
| it | corriere_dello_sport | 26/11 07:13 | transfer | napoli | - | Mercato Napoli, due acquisti a gennaio: ecco i nomi sulla lista |
| fr | rmc_sport | 22/11 23:23 | transfer | atletico | - | Atlético de Madrid |
| it | corriere_dello_sport | 26/11 09:15 | transfer | - | - | Qualcosa è cambiato |
| fr | rmc_sport | 26/11 16:28 | transfer | man-utd | - | Manchester United |
| en | football365 | 24/11 09:31 | transfer | man-utd | - | Man Utd relegation might bring ‘de-leeching’ that the club needs |

### loại `result`: 2 bài

| lang | nguồn | giờ | loại | đội (tiêu đề) | người (tiêu đề) | tiêu đề |
|---|---|---|---|---|---|---|
| en | football_italia | 23/11 14:53 | result | milan | alvini, fabregas | Fabregas praises Alvini despite 5-1 loss vs. Milan: Como will use the same approach |
| es | marca | 25/11 22:19 | result | inter, milan, stuttgart | - | Inter de Milan 2-0 Stuttgart / Resumen |
