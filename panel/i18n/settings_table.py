# MPO Host: THE table of the host's CREATE GAME settings (the project's notes). One entry a setting; the
# CREATE GAME page draws its rows from it and the server's agent receives the values by these ids. gen_i18n.py
# turns it into the C++ table (settings_table.inc) and the strings (labels, help, values in the 6 languages).
# A field decoded later, or a new one: change or add its entry here; no page code to touch.
#
# The words of the rows in French, German, Italian and Spanish follow the game's own (ntmenu2 minifont.fcx of the European
# disc ULES01003, text id = the English one + 871 x language), except where the game's are wrong or unclear: its
# French and Spanish DISPLAY OFF / DISPLAY ON are swapped.
#
# Fields of an entry:
#   key       the setting's id (the settings file's and the agent's key)
#   section   basic, detailed, common, rule, weapons (the game's own pages: BASIC INFO, DETAILED SETTINGS,
#             HOST INFO / COMMON SETTINGS, HOST INFO / one block a rule, WEAPON / ITEM LIMITS; the rotation and
#             TEAM SELECT have their own drawing)
#   rule      for section "rule": the rule id (0 DM, 1 TDM, 2 CM / CM+, 3 TCM, 4 SR, 6 CR)
#   games     "both", "mpo", "plus"
#   type      "choice" (values), "number" (lo..hi by step, unit), "text" (max length), "fixed" (shown, not editable)
#   steps     the values in the order the game's RIGHT steps through them (they wrap): a number row's option list, or a
#             choice row's stored values in the game's order (YES before NO); absent: lo..hi in order. Every option list
#             is the game's own, read from ntmenu2's row descriptors on the six discs, the same on the three MPO+ discs
#             and on the three MPO discs (tools/re/addr/<DISC>.json `host_settings`, the project's notes)
#   default   the value a new host gets (a choice's index, a number)
#   decoded   True: where the value lives is known (the server can apply it, to the bots as to the players): every
#             Host Info row of MPO+ was changed alone in the game and read back in the settings struct (MPO+ US,
#             the project's notes); MPO's rows take MPO+'s places until an MPO disc is checked (MPO_MAPPED
#             below; the page tags them MPO+ MAP). False: not located yet: the page marks the row NOT DECODED
#   zero      (numbers) the word the game shows for 0 (TEAM CAPTURE MISSION's tickets: NOT AVAILABLE)
#   seen      True: the option's name is in the game's own CREATE GAME text: ntmenu2 minifont.fcx of ULUS10202 (MPO,
#             strings 0x157..0x1a5) and ULUS10290 (MPO+, 0x1f3..0x24c), read by this program's extraction;
#              the EU discs hold the same English rows. False: not in that text.
#   games     which game's CREATE GAME has it (the two discs' lists above): MPO has no SHOOTING RANGE, CHAT ROOM, nor the
#             ten MPO+ rows FULTON .. SURROUND INDICATOR DISPLAY, nor STEALTH.
#   No LOCK-ON host option exists in either game (searched in the four discs' ntmenu2 text, 14/12): not in the table.
#   HEAD SHOT and NUMBER OF ROUNDS are words of MPO+'s text but no Host Info row of MPO+ (the 41 rows of MEMORY_MAP.md
#   4.4): not in MPO+'s list. MPO's text has NUMBER OF ROUNDS and STANDARD VS RATING lines too, but MPO's CREATE GAME
#   has no such row: its 29 Customize rows were each changed alone on MPO EU and read back, and
#   they are exactly this table's MPO rows (MODE, HOST-ONLY .. TEAM AUTO-BALANCE, 10 rule rows, 10 limits).
#   where     the place in the game's settings (the project's notes)
#   label, help: (en, fr, de, it, es, ja); values: a list of (en, fr, de, it, es, ja), or a shared set's name
#
# Defaults: MOCK BATTLE's values (flags 0xD1A2).

YESNO = "yesno"        # NO, YES
ALLOW = "allow"        # ALLOWED, PROHIBITED (the game's words, 0x151 / 0x152)
ONOFF = "onoff"        # OFF, ON
YES_FIRST = [1, 0]     # the game's order of a YES / NO row (and PROHIBITED / ALLOWED): YES first
ROUND_TIMES = [3, 5, 10, 15, 20, 30, 60, 90]                 # every ROUND TIME (MINUTES) row
TDM_TICKETS = [1, 3, 5, 10, 15, 20, 30, 60, 90]              # TEAM DEATHMATCH: NUMBER OF TICKETS
TCM_TICKETS = [0, 1, 3, 5, 10, 15, 20, 30, 60, 90]           # TEAM CAPTURE MISSION: NOT AVAILABLE, then the same
KEEP_TIMES = [0, 5, 10, 15, 20, 30, 40, 50, 60, 90]          # every CAPTURE KEEP TIME row
SHARED = {
    "yesno": [("NO", "NON", "NEIN", "NO", "NO", "いいえ"), ("YES", "OUI", "JA", "SÌ", "SÍ", "はい")],
    "allow": [("ALLOWED", "AUTORISÉ", "ERLAUBT", "CONSENTITO", "PERMITIDO", "許可"), ("PROHIBITED", "INTERDIT", "VERBOTEN", "VIETATO", "PROHIBIDO", "禁止")],
    "onoff": [("OFF", "NON", "AUS", "NO", "NO", "オフ"), ("ON", "OUI", "AN", "SÌ", "SÍ", "オン")],
}

UNITS = {
    "minutes": ("MIN", "MIN", "MIN", "MIN", "MIN", "分"),
    "seconds": ("S", "S", "S", "S", "S", "秒"),
    "people": ("PLAYERS", "JOUEURS", "SPIELER", "GIOCATORI", "JUGADORES", "人"),
    "rounds": ("ROUNDS", "MANCHES", "RUNDEN", "ROUND", "RONDAS", "ラウンド"),
    "wins": ("WINS", "VICTOIRES", "SIEGE", "VITTORIE", "VICTORIAS", "勝"),
    "tickets": ("TICKETS", "TICKETS", "TICKETS", "TICKET", "TICKETS", "チケット"),
}

RULE_NAMES = {0: "DEATHMATCH", 1: "TEAM DEATHMATCH", 2: "CAPTURE MISSION", 3: "TEAM CAPTURE MISSION", 4: "SHOOTING RANGE", 6: "CHAT ROOM"}

SETTINGS = [
    # ---- BASIC INFO -------------------------------------------------------------------------------------------------
    dict(key="name", section="basic", games="both", type="text", default=15, decoded=True, seen=True, where="+0x04",
         label=("HOST NAME", "NOM DE L'HÔTE", "HOST-NAME", "NOME HOST", "NOMBRE DEL ANFITRIÓN", "ホスト名"),
         help=("The game's name in the lobby's list: 3 to 15 characters, capitals, digits and the game's own symbols.",
               "Le nom de la partie dans la liste du lobby : 3 à 15 caractères, majuscules, chiffres et symboles du jeu.",
               "Der Name des Spiels in der Lobby-Liste: 3 bis 15 Zeichen, Großbuchstaben, Ziffern und die Zeichen des Spiels.",
               "Il nome della partita nell'elenco della lobby: da 3 a 15 caratteri, maiuscole, cifre e simboli del gioco.",
               "El nombre de la partida en la lista del lobby: de 3 a 15 caracteres, mayúsculas, cifras y símbolos del juego.",
               "ロビーの一覧に出るゲーム名。英大文字、数字、ゲームの記号で3～15文字。")),
    dict(key="comment", section="basic", games="both", type="text", default=128, decoded=True, seen=True, where="+0x15, as it is typed; empty: the bot notice (RoomComment)",
         label=("COMMENTS", "COMMENTAIRES", "KOMMENTAR", "COMMENTI", "COMENTARIOS", "コメント"),
         help=("The room's comment, exactly as players read it under the room list. Nothing is added to it.",
               "Le commentaire de la salle, exactement comme les joueurs le lisent sous la liste des salles. Rien n'y est ajouté.",
               "Der Kommentar des Raums, genau wie die Spieler ihn unter der Raumliste lesen. Nichts wird hinzugefügt.",
               "Il commento della stanza, esattamente come lo leggono i giocatori sotto l'elenco delle stanze. Non si aggiunge nulla.",
               "El comentario de la sala, exactamente como lo leen los jugadores bajo la lista de salas. No se añade nada.",
               "ルームのコメント。ルーム一覧の下でプレイヤーが読む文そのままです。何も追加されません。")),
    dict(key="password", section="basic", games="both", type="text", default=15, decoded=True, seen=True, where="flag +0x96 and +0x97",
         label=("PASSWORD LOCK", "MOT DE PASSE DE LA SALLE", "PASSWORT", "PASSWORD", "CONTRASEÑA", "パスワード"),
         help=("Empty: everyone may join. Kept encrypted on this PC; never shown in a log.",
               "Vide : tout le monde peut rejoindre. Gardé chiffré sur ce PC ; jamais dans un journal.",
               "Leer: alle dürfen beitreten. Verschlüsselt auf diesem PC; nie in einem Protokoll.",
               "Vuoto: tutti possono entrare. Conservata cifrata su questo PC; mai in un registro.",
               "Vacía: todos pueden entrar. Se guarda cifrada en este PC; nunca aparece en un registro.",
               "空欄なら誰でも参加できます。このPCに暗号化して保存し、ログには出しません。")),

    # ---- DETAILED SETTINGS (Select Detailed Settings, then MODE: Host Info's first row) ---------------------------------
    # The presets as the game has them: each sets the rows listed in PRESETS below and makes the
    # rows read-only; CUSTOMIZE starts from the last preset and makes every row editable.
    dict(key="preset", section="detailed", games="both", type="choice", default=1, decoded=True, seen=True,
         where="Select Detailed Settings: a menu choice, no field of its own; what each preset writes: PRESETS",
         label=("BATTLE SETTINGS", "RÉGLAGES DE COMBAT", "KAMPFEINSTELLUNGEN", "IMPOSTAZIONI BATTAGLIA", "AJUSTES DE COMBATE", "バトル設定"),
         values=[("FIRST BATTLE", "PREMIER COMBAT", "ERSTER KAMPF", "PRIMA BATTAGLIA", "PRIMERA BATALLA", "ファーストバトル"),
                 ("MOCK BATTLE", "SIMULATION DE COMBAT", "SCHEINKAMPF", "BATTAGLIA SIMULATA", "BATALLA SIMULADA", "模擬戦"),
                 ("REAL BATTLE", "COMBAT RÉEL", "ECHTER KAMPF", "BATTAGLIA REALE", "BATALLA REAL", "実戦"),
                 ("CUSTOMIZE", "PERSONNALISER", "PERSONALISIEREN", "PERSONALIZZA", "PERSONALIZAR", "カスタマイズ")],
         help=("The game's four starts. FIRST BATTLE: for beginners (no friendly fire). MOCK BATTLE: training for Real Battle, SaveMGO's default. REAL BATTLE: REAL COMBAT, ranked. A preset sets the rows and leaves them read-only; CUSTOMIZE makes every row editable.",
               "Les quatre départs du jeu. PREMIER COMBAT : pour débuter (pas de tir ami). SIMULATION DE COMBAT : entraînement au combat réel, le défaut de SaveMGO. COMBAT RÉEL : le mode COMBAT RÉEL (RC), classé. Un préréglage fixe les lignes en lecture seule ; PERSONNALISER les rend toutes modifiables.",
               "Die vier Vorlagen des Spiels. ERSTER KAMPF: für Anfänger (kein Eigenbeschuss). SCHEINKAMPF: Training für den echten Kampf, SaveMGOs Standard. ECHTER KAMPF: der ECHTKAMPF-MODUS (RC), gewertet. Eine Vorlage setzt die Zeilen schreibgeschützt; PERSONALISIEREN macht alle änderbar.",
               "Le quattro partenze del gioco. PRIMA BATTAGLIA: per principianti (niente fuoco amico). BATTAGLIA SIMULATA: allenamento alla battaglia reale, il valore base di SaveMGO. BATTAGLIA REALE: la modalità COMBATTIMENTO REALE (RC), classificata. Un preset fissa le righe in sola lettura; PERSONALIZZA le rende tutte modificabili.",
               "Los cuatro inicios del juego. PRIMERA BATALLA: para principiantes (sin fuego amigo). BATALLA SIMULADA: entrenamiento para el combate real, el valor de SaveMGO. BATALLA REAL: el modo COMBATE REAL (RC), clasificatorio. Un ajuste fija las filas como solo lectura; PERSONALIZAR las hace editables.",
               "ゲームの4種類の開始設定。ファーストバトル：初心者向け（フレンドリーファイアなし）。模擬戦：実戦の訓練、SaveMGO の標準。実戦：リアルコンバット、ランクあり。プリセットは各行を設定して変更不可にし、カスタマイズで全行を変更できます。")),
    # the game type (Snake, REQUIREMENTS.md A11): VR is unranked, the default; REAL COMBAT is ranked
    dict(key="mode", section="detailed", games="both", type="choice", default=1, decoded=True, seen=True,
         where="Host Info row 0: settings flags +0x2F0 bits 0x40000 and 0x80000; index 0 RC = both set, 1 VR = both clear",
         label=("MODE (GAME TYPE)", "MODE (TYPE DE PARTIE)", "MODUS (SPIELART)", "MODALITÀ (TIPO DI PARTITA)", "MODO (TIPO DE PARTIDA)", "モード（試合の種類）"),
         values=[("REAL COMBAT MODE (RC)", "MODE COMBAT RÉEL (RC)", "ECHTKAMPF-MODUS (RC)", "COMBATTIMENTO REALE (RC)", "COMBATE REAL (RC)", "リアルコンバット (RC)"),
                 ("VR MODE (VR)", "MODE VR (VR)", "VR-MODUS (VR)", "MODALITÀ VR (VR)", "MODO VR (VR)", "VRモード (VR)")],
         help=("Chosen before the game is created. VR is unranked, the default: no statistics report leaves the room. REAL COMBAT is ranked: real players' reports go to SaveMGO, and a soldier killed and not saved (fulton, white flag) is lost at the game's end. The dolls play in both.",
               "Choisi avant la création de la partie. Le VR n'est pas classé (défaut) : aucun rapport de statistiques ne sort de la salle. Le COMBAT RÉEL est classé : les rapports des vrais joueurs vont à SaveMGO, et un soldat tué et non sauvé (fulton, drapeau blanc) est perdu à la fin. Les dolls jouent dans les deux.",
               "Wird vor dem Erstellen des Spiels gewählt. VR ist ungewertet (Standard): kein Statistikbericht verlässt den Raum. ECHTKAMPF ist gewertet: die Berichte echter Spieler gehen an SaveMGO, und ein getöteter, nicht geretteter Soldat (Fulton, weiße Fahne) ist am Ende verloren. Die Dolls spielen in beiden.",
               "Scelto prima di creare la partita. Il VR non è classificato (base): nessun rapporto statistico esce dalla stanza. Il COMBATTIMENTO REALE è classificato: i rapporti dei giocatori veri vanno a SaveMGO, e un soldato ucciso e non salvato (fulton, bandiera bianca) è perso alla fine. I doll giocano in entrambi.",
               "Se elige antes de crear la partida. VR no es clasificatorio (por defecto): ningún informe de estadísticas sale de la sala. El COMBATE REAL es clasificatorio: los informes de los jugadores reales van a SaveMGO, y un soldado muerto y no salvado (fulton, bandera blanca) se pierde al final. Los dolls juegan en ambos.",
               "試合作成前に選びます。VR はランクなし（標準）：成績報告はルームから出ません。リアルコンバットはランクあり：本物のプレイヤーの報告は SaveMGO に送られ、倒されて救われなかった兵士（フルトン、白旗）は試合終了時に失われます。DOLL はどちらでも戦います。")),

    # ---- HOST INFO: the rows in the game's screen order (rows 1 to 16 of MEMORY_MAP.md 4.4) ----------------------------
    dict(key="fulton", section="common", games="plus", type="choice", default=1, decoded=True, seen=True, steps=YES_FIRST,
         where="row 1: u8 +0x2FC: 1 YES, 0 NO (presets write 0xFF, shown YES)",
         label=("FULTON RESTRICTION", "RESTRICTION FULTON", "FULTON-BESCHRÄNKUNG", "LIMITE FULTON", "RESTRICCIÓN FULTON", "フルトン制限"), values=YESNO,
         help=("YES: the fulton may be used. In Real Combat a player (or a doll) saves his own soldier with it at his death (SELECT + L) so he is not lost; it never takes anyone else's.",
               "OUI : le fulton est permis. En combat réel, un joueur (ou un doll) sauve son propre soldat à sa mort (SELECT + L) pour ne pas le perdre ; il ne prend jamais celui d'un autre.",
               "JA: der Fulton ist erlaubt. Im Echtkampf rettet ein Spieler (oder ein Doll) damit beim Tod den eigenen Soldaten (SELECT + L); er nimmt nie den eines anderen.",
               "SÌ: il fulton è consentito. In combattimento reale un giocatore (o un doll) salva il proprio soldato alla morte (SELECT + L) per non perderlo; non prende mai quello di altri.",
               "SÍ: se permite el fulton. En combate real un jugador (o un doll) salva a su propio soldado al morir (SELECT + L) para no perderlo; nunca se lleva el de otro.",
               "「はい」でフルトンを使えます。リアルコンバットでは死亡時に自分の兵士を救出（SELECT + L）し、失わずに済みます。他人の兵士を奪うことはありません。")),
    dict(key="white_flag", section="common", games="plus", type="choice", default=1, decoded=True, seen=True, steps=YES_FIRST,
         where="row 2: u8 +0x2FD: as the fulton",
         label=("WHITE FLAG RESTRICTION", "RESTRICTION DRAPEAU BLANC", "WEISSE-FAHNE-BESCHRÄNKUNG", "LIMITE BANDIERA BIANCA", "RESTRICCIÓN BANDERA BLANCA", "白旗制限"), values=YESNO,
         help=("YES: the white flag may be raised (START > WHITE FLAG). In Real Combat it saves the soldiers lost in this game, for points; the dolls raise it as players may.",
               "OUI : le drapeau blanc est permis (START > DRAPEAU BLANC). En combat réel, il sauve les soldats perdus dans la partie, contre des points ; les dolls le lèvent comme les joueurs.",
               "JA: die weiße Fahne ist erlaubt (START > WEISSE FAHNE). Im Echtkampf rettet sie die in diesem Spiel verlorenen Soldaten gegen Punkte; die Dolls hissen sie wie Spieler.",
               "SÌ: la bandiera bianca è consentita (START > BANDIERA BIANCA). In combattimento reale salva i soldati persi nella partita, in cambio di punti; i doll la alzano come i giocatori.",
               "SÍ: se permite la bandera blanca (START > BANDERA BLANCA). En combate real salva a los soldados perdidos en la partida, a cambio de puntos; los dolls la levantan como los jugadores.",
               "「はい」で白旗を使えます（START > 白旗）。リアルコンバットではポイントと引き換えにこの試合で失った兵士を救います。DOLL もプレイヤー同様に使います。")),
    dict(key="member_restrict", section="common", games="plus", type="choice", default=0, decoded=True, seen=True,
         where="row 3: u8 +0x2FE: index + 1 (1 to 4)",
         label=("MEMBER RESTRICTION", "RESTRICTION DE MEMBRES", "MITGLIEDERBESCHRÄNKUNG", "LIMITE MEMBRI", "RESTRICCIÓN DE MIEMBROS", "メンバー制限"),
         values=[("1 OR MORE SOLDIERS", "1 SOLDAT OU PLUS", "1 SOLDAT ODER MEHR", "1 O PIÙ SOLDATI", "1 SOLDADO O MÁS", "1人以上"),
                 ("2 OR MORE SOLDIERS", "2 SOLDATS OU PLUS", "2 SOLDATEN ODER MEHR", "2 O PIÙ SOLDATI", "2 SOLDADOS O MÁS", "2人以上"),
                 ("3 OR MORE SOLDIERS", "3 SOLDATS OU PLUS", "3 SOLDATEN ODER MEHR", "3 O PIÙ SOLDATI", "3 SOLDADOS O MÁS", "3人以上"),
                 ("4 SOLDIERS", "4 SOLDATS", "4 SOLDATEN", "4 SOLDATI", "4 SOLDADOS", "4人")],
         help=("The smallest team a player may bring. The dolls always bring 4.", "La plus petite équipe admise. Les dolls en amènent toujours 4.",
               "Die kleinste erlaubte Truppe. Die Dolls bringen immer 4.", "La squadra più piccola ammessa. I doll ne portano sempre 4.",
               "El equipo más pequeño admitido. Los dolls llevan siempre 4.", "参加に必要な最少人数。DOLL は常に4人です。")),
    dict(key="recovery", section="common", games="plus", type="number", lo=1, hi=5, step=1, default=3, unit="", decoded=True, seen=True,
         where="row 4: u8 +0x2FF: 1 to 5",
         label=("RECOVERY SPEED", "VITESSE DE RÉCUPÉRATION", "ERHOLUNGSTEMPO", "VELOCITÀ DI RECUPERO", "VELOCIDAD DE RECUPERACIÓN", "回復速度"),
         help=("How fast knocked-out soldiers wake up: the higher, the faster.", "Vitesse de réveil des soldats assommés : plus c'est haut, plus c'est rapide.",
               "Wie schnell bewusstlose Soldaten aufwachen: je höher, desto schneller.", "Quanto in fretta si risvegliano i soldati svenuti: più alto, più veloce.",
               "Lo rápido que despiertan los soldados inconscientes: cuanto más alto, más rápido.", "気絶からの回復の速さ。大きいほど速く回復します。")),
    dict(key="kick_type", section="common", games="plus", type="choice", default=1, decoded=True, seen=True,
         where="row 5: u8 +0x300: 0 IMMEDIATE, 1 VOTE",
         label=("KICK TYPE", "TYPE D'EXPULSION", "AUSSCHLUSSART", "TIPO DI ESPULSIONE", "TIPO DE EXPULSIÓN", "キックの方法"),
         values=[("IMMEDIATE", "IMMÉDIAT", "SOFORT", "IMMEDIATA", "INMEDIATA", "即時"), ("VOTE", "VOTE", "ABSTIMMUNG", "VOTO", "VOTACIÓN", "投票")],
         help=("How a player is ejected: at once by the host, or by the players' vote.", "Comment un joueur est expulsé : tout de suite par l'hôte, ou par vote des joueurs.",
               "Wie ein Spieler ausgeschlossen wird: sofort durch den Host oder per Abstimmung.", "Come viene espulso un giocatore: subito dall'host o col voto dei giocatori.",
               "Cómo se expulsa a un jugador: al instante por el host o por votación.", "退場のさせ方：ホストが即時に、またはプレイヤーの投票で。")),
    dict(key="member_change", section="common", games="plus", type="choice", default=1, decoded=True, seen=True, steps=YES_FIRST,
         where="row 6: settings flags bit 0x200000: YES = set",
         label=("MEMBER CHANGE", "CHANGEMENT DE MEMBRE", "MITGLIEDERWECHSEL", "CAMBIO MEMBRO", "CAMBIO DE MIEMBRO", "メンバーチェンジ"), values=YESNO,
         help=("Whether a player may change soldier during the game.", "Permet ou non de changer de soldat pendant la partie.", "Ob man im Spiel den Soldaten wechseln darf.",
               "Se si può cambiare soldato durante la partita.", "Si se puede cambiar de soldado durante la partida.", "ゲーム中に兵士を交代できるか。")),
    dict(key="damage_rev", section="common", games="plus", type="choice", default=1, decoded=True, seen=True, steps=YES_FIRST,
         where="row 7: settings flags bit 0x800000: YES = set",
         label=("DAMAGE REVISION", "RECTIFICATION DES DÉGÂTS", "SCHADENSKORREKTUR", "CORREZIONE DANNI", "CORRECCIÓN DE DAÑO", "ダメージ補正"), values=YESNO,
         help=("Damage follows the team sizes when they are unbalanced.", "Les dégâts suivent la taille des équipes quand elles sont déséquilibrées.",
               "Der Schaden richtet sich nach der Teamgröße, wenn sie ungleich ist.", "I danni seguono la dimensione delle squadre se sbilanciate.",
               "El daño sigue el tamaño de los equipos cuando están desequilibrados.", "人数差があるとき、ダメージを人数で補正します。")),
    dict(key="surround", section="common", games="plus", type="choice", default=1, decoded=True, seen=True, steps=YES_FIRST,
         where="row 8: weapon / item word +0x25C bit 0x1000: set = DISPLAY OFF (index 0)",
         label=("SURROUND INDICATOR DISPLAY", "INDICATEUR D'ENVIRONNEMENT", "UMGEBUNGSANZEIGE", "INDICATORE AMBIENTALE", "INDICADOR DE ENTORNO", "サラウンドインジケーター"),
         values=[("DISPLAY OFF", "MASQUÉ", "AUS", "NASCOSTO", "OCULTO", "非表示"), ("DISPLAY ON", "AFFICHÉ", "AN", "VISIBILE", "VISIBLE", "表示")],
         help=("The Surround Indicator on screen. The dolls read it only when it is shown, as players do.", "L'indicateur d'environnement à l'écran. Les dolls ne le lisent que s'il est affiché, comme les joueurs.",
               "Die Umgebungsanzeige. Die Dolls lesen sie nur, wenn sie angezeigt wird, wie Spieler.", "L'indicatore a schermo. I doll lo leggono solo se visibile, come i giocatori.",
               "El indicador en pantalla. Los dolls lo leen solo si se muestra, como los jugadores.", "画面のサラウンドインジケーター。表示されるときだけ DOLL も使います。")),
    dict(key="host_only", section="common", games="both", type="fixed", default=1, decoded=True, seen=True,
         where="row 9: u8 +0xA7: YES = 1, the host does not play and MAX NUMBER OF PLAYERS goes up by 1",
         label=("HOST-ONLY", "HÔTE SEULEMENT", "NUR HOST", "SOLO HOST", "SÓLO ANFITRIÓN", "ホスト専用"), values=YESNO,
         help=("YES: the host bot does not play and takes no seat, so one more doll fits. NO: it plays and takes a seat. One switch for every host of the server, from its next start.",
               "OUI : le bot hôte ne joue pas et ne prend pas de place, un doll de plus peut donc entrer. NON : il joue et prend une place. Un seul réglage pour tous les hôtes du serveur, dès leur prochain démarrage.",
               "JA: Der Host-Bot spielt nicht mit und belegt keinen Platz, also passt eine Doll mehr hinein. NEIN: Er spielt mit und belegt einen Platz. Ein Schalter für alle Hosts des Servers, ab ihrem nächsten Start.",
               "SÌ: il bot host non gioca e non occupa posti, quindi entra un doll in più. NO: gioca e occupa un posto. Un solo interruttore per tutti gli host del server, dal loro prossimo avvio.",
               "SÍ: el bot host no juega ni ocupa puesto, así que cabe un doll más. NO: juega y ocupa un puesto. Un solo interruptor para todos los hosts del servidor, desde su próximo arranque.",
               "はい：ホストボットはプレイせず席も使わないので、DOLL がもう1体入れます。いいえ：プレイして席を1つ使います。サーバーの全ホスト共通の設定で、次の起動から有効です。")),
    dict(key="unique", section="common", games="both", type="choice", default=1, decoded=True, seen=True, steps=YES_FIRST,
         where="row 10: settings flags bit 0x100: ADD = set",
         label=("UNIQUE CHARACTER", "PERSONNAGES UNIQUES", "EINZIGARTIGER CHARAKTER", "PERSONAGGIO UNICO", "PERSONAJE ÚNICO", "ユニークキャラクター"),
         values=[("DON'T ADD", "NE PAS AJOUTER", "NICHT HINZUFÜGEN", "NON AGGIUNGERE", "NO AÑADIR", "加えない"), ("ADD", "AJOUTER", "HINZUFÜGEN", "AGGIUNGI", "AÑADIR", "加える")],
         help=("Whether unique characters may be used.", "Autorise ou non les personnages uniques.", "Ob einzigartige Charaktere erlaubt sind.",
               "Consente o no i personaggi unici.", "Permite o no los personajes únicos.", "ユニークキャラクターの使用を許可するか。")),
    dict(key="max_players", section="common", games="both", type="number", lo=2, hi=6, step=1, default=6, unit="people", decoded=True, seen=True,
         where="row 11: u8 +0x265: 2 to 6",
         label=("MAX NUMBER OF PLAYERS", "NOMBRE MAX. DE JOUEURS", "MAX. SPIELERZAHL", "NUMERO MAX DI GIOCATORI", "NÚMERO MÁX. DE JUGADORES", "最大人数"),
         help=("Players who can join, the host and the dolls included. The DOLLS page can keep one seat free for a real player.",
               "Joueurs admis, l'hôte et les dolls compris. La page DOLLS peut garder une place libre pour un vrai joueur.",
               "Spieler im Spiel, Host und Dolls eingeschlossen. Die Seite DOLLS kann einen Platz für einen echten Spieler freihalten.",
               "Giocatori ammessi, host e doll compresi. La pagina DOLL può tenere un posto libero per un giocatore vero.",
               "Jugadores admitidos, el host y los dolls incluidos. La página DOLLS puede dejar un puesto libre para un jugador real.",
               "参加できる人数（ホストと DOLL を含む）。DOLLS ページで本物のプレイヤー用に1席空けられます。")),
    dict(key="vs_rating", section="common", games="both", type="choice", default=0, decoded=True, seen=True,
         where="row 12 (MPO row 4): kind u8 +0x27E and value u32 +0x280: NO = 0 / 0, -N = 2 / N, N- = 1 / N; index 0 NO, 1 to 9 -1000 to -9000, 10 to 18 1000- to 9000-",
         label=("VS RATING LIMIT", "LIMITE DE NIVEAU VS", "VS-RATING-GRENZE", "LIMITE VS RATING", "LÍMITE DE VS RATING", "VSレーティング制限"),
         values=[("NO", "NON", "NEIN", "NO", "NO", "いいえ")] + [("-%d" % n,) * 6 for n in range(1000, 10000, 1000)] + [("%d-" % n,) * 6 for n in range(1000, 10000, 1000)],
         help=("Who may join by Vs. Rating: NO, anyone; -1000 to -9000, players rated that much or less (-1000: beginners); 1000- to 9000-, players rated that much or more.",
               "Qui peut rejoindre selon le niveau VS (Vs. Rating) : NON, tout le monde ; -1000 à -9000, les joueurs notés jusqu'à cette valeur (-1000 : débutants) ; 1000- à 9000-, les joueurs notés au moins autant.",
               "Wer nach Vs.-Rating beitreten darf: NEIN, alle; -1000 bis -9000, Spieler bis zu diesem Wert (-1000: Anfänger); 1000- bis 9000-, Spieler ab diesem Wert.",
               "Chi può entrare in base al Vs. Rating: NO, tutti; da -1000 a -9000, i giocatori fino a quel valore (-1000: principianti); da 1000- a 9000-, i giocatori da quel valore in su.",
               "Quién puede entrar según el Vs. Rating: NO, cualquiera; de -1000 a -9000, jugadores con ese valor o menos (-1000: novatos); de 1000- a 9000-, jugadores con ese valor o más.",
               "VSレーティングによる参加制限。いいえ：誰でも。-1000〜-9000：その値以下のプレイヤー（-1000 は初心者向け）。1000-〜9000-：その値以上のプレイヤー。")),
    dict(key="ff", section="common", games="both", type="choice", default=1, decoded=True, seen=True, steps=YES_FIRST,
         where="row 13: settings flags bit 0x1000: YES = set",
         label=("FRIENDLY FIRE", "TIR AMI", "EIGENBESCHUSS", "FUOCO AMICO", "FUEGO AMIGO", "フレンドリーファイア"), values=YESNO,
         help=("Shots hurt teammates too (dolls as players).", "Les tirs blessent aussi les coéquipiers (dolls comme joueurs).",
               "Schüsse treffen auch Teamkameraden (Dolls wie Spieler).", "I colpi feriscono anche i compagni (doll come giocatori).",
               "Los disparos hieren también a los compañeros (dolls como jugadores).", "味方にも弾が当たります（DOLL もプレイヤーと同じ）。")),
    dict(key="tk_eject", section="common", games="both", type="choice", default=0, decoded=True, seen=True, steps=YES_FIRST,
         where="row 14: settings flags bit 0x10000: YES = set",
         label=("EJECT FOR KILLING TEAMMATE", "EXPULSION DES TUEURS D'ALLIÉS", "AUSSCHLUSS BEI TEAMKILL", "ESPULSIONE PER UCCISIONE ALLEATI", "EXPULSIÓN POR MATAR ALIADOS", "味方殺しで退場"), values=YESNO,
         help=("A player who kills a certain number of allies in a round leaves the game.", "Un joueur qui tue un certain nombre d'alliés dans une manche est expulsé.",
               "Wer in einer Runde eine bestimmte Zahl Verbündeter tötet, fliegt raus.", "Chi uccide un certo numero di alleati in un round viene espulso.",
               "Quien mate cierto número de aliados en una ronda es expulsado.", "1ラウンドで一定数の味方を倒すと退場。")),
    dict(key="idle_eject", section="common", games="both", type="choice", default=1, decoded=True, seen=True, steps=YES_FIRST,
         where="row 15: settings flags bit 0x8000: YES = set",
         label=("EJECT FOR BEING INACTIVE", "EXPULSION POUR INACTIVITÉ", "AUSSCHLUSS BEI INAKTIVITÄT", "ESPULSIONE PER INATTIVITÀ", "EXPULSIÓN POR INACTIVIDAD", "放置で退場"), values=YESNO,
         help=("An inactive player leaves the game.", "Un joueur inactif est expulsé.", "Inaktive Spieler werden ausgeschlossen.", "Un giocatore inattivo viene espulso.",
               "Un jugador inactivo es expulsado.", "操作しないプレイヤーは退場します。")),
    dict(key="auto_balance", section="common", games="both", type="choice", default=1, decoded=True, seen=True, steps=YES_FIRST,
         where="row 16: settings flags bit 0x4000: YES = set",
         label=("TEAM AUTO-BALANCE", "ÉQUILIBRAGE AUTO DES ÉQUIPES", "AUTO-TEAMAUSGLEICH", "BILANCIAMENTO AUTO", "EQUILIBRIO AUTOMÁTICO", "チーム自動調整"), values=YESNO,
         help=("Teams are balanced when one has more players. The dolls change side as players do.", "Les équipes sont équilibrées si l'une a plus de joueurs. Les dolls changent de camp comme les joueurs.",
               "Teams werden ausgeglichen, wenn eines mehr Spieler hat. Dolls wechseln wie Spieler.", "Le squadre vengono bilanciate se una ha più giocatori. I doll cambiano lato come i giocatori.",
               "Los equipos se equilibran si uno tiene más jugadores. Los dolls cambian de bando como los jugadores.", "人数が偏るとチームを調整します。DOLL もプレイヤーと同様に移動します。")),

    # ---- HOST INFO: one block a rule (rows 17 to 29) ---------------------------------------------------------------------
]

TIME = ("ROUND TIME (MINUTES)", "DURÉE DE MANCHE (MIN)", "RUNDENZEIT (MIN)", "DURATA ROUND (MIN)", "TIEMPO DE RONDA (MIN)", "ラウンド時間（分）")
ROUNDS = ("NUMBER OF ROUNDS", "NOMBRE DE MANCHES", "ANZAHL DER RUNDEN", "NUMERO DI ROUND", "NÚMERO DE RONDAS", "ラウンド数")
WIN = ("WIN COUNT", "VICTOIRES REQUISES", "BENÖTIGTE SIEGE", "VITTORIE NECESSARIE", "VICTORIAS NECESARIAS", "勝利数")
TICKETS = ("NUMBER OF TICKETS", "NOMBRE DE TICKETS", "ANZAHL DER TICKETS", "NUMERO DI TICKET", "NÚMERO DE TICKETS", "チケット数")
KEEP = ("CAPTURE KEEP TIME", "TEMPS DE CAPTURE", "HALTEZEIT", "TEMPO DI POSSESSO", "TIEMPO DE POSESIÓN", "キープ時間")
NOT_AVAILABLE = ("NOT AVAILABLE", "NON DISPONIBLE", "NICHT VERFÜGBAR", "NON DISPONIBILE", "NO DISPONIBLE", "なし")


def _h(en, fr, de, it, es, ja):
    return (en, fr, de, it, es, ja)


# The rule records are 0x14 bytes from +0x284 in the screen's order (DM, TDM, CM+, TCM, SR: +0 id, +4 tickets, +8 round
# time, +0xC win count, +0x10 keep time), CHAT ROOM's round time at +0x2E4. The rows each game
# shows: MPO+ US rows 17 to 29; MPO EU rows 9 to 18 (the same fields as MPO+'s, and no NUMBER OF
# ROUNDS row and no CAPTURE MISSION win count, though MPO's text has those words: so neither is in the table).
RECORD = {0: 0x284, 1: 0x298, 2: 0x2AC, 3: 0x2C0, 4: 0x2D4}
for rid, prefix in ((0, "dm"), (1, "tdm"), (2, "cap"), (3, "tcap"), (4, "range"), (6, "chat")):
    g = "plus" if rid in (4, 6) else "both"
    if rid == 1:
        SETTINGS.append(dict(key="tdm_tickets", section="rule", rule=1, games="both", type="number", lo=1, hi=90, step=1, steps=TDM_TICKETS, default=20, unit="tickets", decoded=True, seen=True,
                             where="row 18: i32 +0x29C (the TDM record's tickets)", label=TICKETS,
                             help=_h("The starting number of tickets: a team at zero loses.", "Le nombre de tickets au départ : une équipe à zéro perd.",
                                     "Tickets zu Beginn: ein Team bei null verliert.", "I ticket iniziali: una squadra a zero perde.", "Los tickets iniciales: un equipo a cero pierde.",
                                     "開始時のチケット数。0になったチームの負け。")))
    if rid == 3:
        SETTINGS.append(dict(key="tcap_tickets", section="rule", rule=3, games="both", type="number", lo=0, hi=90, step=1, steps=TCM_TICKETS, default=0, unit="tickets", zero=NOT_AVAILABLE,
                             decoded=True, seen=True,
                             where="row 23: i32 +0x2C4 (the TCM record's tickets): 0 NOT AVAILABLE; changing it sets +0x2C0 and +0x2C4 to 1", label=TICKETS,
                             help=_h("Tickets for TEAM CAPTURE MISSION, or NOT AVAILABLE (no tickets).", "Tickets pour TEAM CAPTURE MISSION, ou NON DISPONIBLE (sans tickets).",
                                     "Tickets für TEAM-CAPTURE-MISSION oder NICHT VERFÜGBAR (keine Tickets).", "Ticket per la MISSIONE DI CATTURA A SQUADRE, o NON DISPONIBILE (senza ticket).",
                                     "Tickets para MISIÓN DE CAPTURA POR EQUIPOS, o NO DISPONIBLE (sin tickets).", "チームキャプチャーミッションのチケット数、または「なし」。")))
    tdef = {0: 10, 1: 10, 2: 5, 3: 5, 4: 5, 6: 10}[rid]
    where_t = ("row 29: i32 +0x2E4 (CHAT ROOM's round time)" if rid == 6 else "i32 +0x%X (the record's round time)" % (RECORD[rid] + 8)) + " [RUN MEMORY_MAP.md 4.4]"
    SETTINGS.append(dict(key=prefix + "_time", section="rule", rule=rid, games=g, type="number", lo=3, hi=90,
                         step=1, steps=ROUND_TIMES, default=tdef, unit="minutes", decoded=True, seen=True, where=where_t,
                         label=TIME, help=_h("The time of a round.", "La durée d'une manche.", "Die Dauer einer Runde.", "La durata di un round.", "La duración de una ronda.", "1ラウンドの時間。")))
    if rid in (1, 3, 4):
        SETTINGS.append(dict(key=prefix + "_win", section="rule", rule=rid, games=g, type="number", lo=1, hi=10, step=1, default=3, unit="wins",
                             decoded=True, seen=True,
                             where="i32 +0x%X (the record's win count)" % (RECORD[rid] + 0xC),
                             label=WIN,
                             help=_h("The rounds a side must win.", "Les manches qu'un camp doit gagner.", "Die Runden, die eine Seite gewinnen muss.", "I round che una parte deve vincere.",
                                     "Las rondas que un bando debe ganar.", "勝つために必要なラウンド数。")))
    if rid in (2, 3):
        SETTINGS.append(dict(key=prefix + "_keep", section="rule", rule=rid, games="both", type="number", lo=0, hi=90, step=1, steps=KEEP_TIMES, default=40 if rid == 2 else 20, unit="seconds",
                             decoded=True, seen=True, where="i32 +0x%X (the record's keep time)" % (RECORD[rid] + 0x10), label=KEEP,
                             help=_h("How long the Kerotan must be held to win.", "Combien de temps garder le Kerotan pour gagner.", "Wie lange der Kerotan gehalten werden muss.",
                                     "Quanto tenere il Kerotan per vincere.", "Cuánto hay que retener al Kerotan para ganar.", "勝利に必要なケロタンのキープ時間。")))

# ---- WEAPON / ITEM LIMITS (rows 30 to 40): the weapon / item word +0x25C, PROHIBITED = set
WEAPONS = [
    ("handguns", 0x1, "both", ("HANDGUNS", "ARMES DE POING", "HANDFEUERWAFFEN", "PISTOLE", "PISTOLAS", "ハンドガン")),
    ("smg", 0x2, "both", ("SUBMACHINE GUNS", "PISTOLETS-MITRAILLEURS", "MASCHINENPISTOLEN", "MITRAGLIETTE", "SUBFUSILES", "サブマシンガン")),
    ("rifles", 0x4, "both", ("ASSAULT RIFLES", "FUSILS D'ASSAUT", "STURMGEWEHRE", "FUCILI D'ASSALTO", "FUSILES DE ASALTO", "アサルトライフル")),
    ("shotguns", 0x8, "both", ("SHOTGUNS", "FUSILS À POMPE", "SCHROTFLINTEN", "FUCILI A POMPA", "ESCOPETAS", "ショットガン")),
    ("snipers", 0x10, "both", ("SNIPER RIFLES", "FUSILS DE PRÉCISION", "SCHARFSCHÜTZENGEWEHRE", "FUCILI DI PRECISIONE", "FUSILES DE PRECISIÓN", "スナイパーライフル")),
    ("heavy", 0x20, "both", ("HEAVY WEAPONS", "ARMES LOURDES", "SCHWERE WAFFEN", "ARMI PESANTI", "ARMAS PESADAS", "重火器")),
    ("knives", 0x40, "both", ("KNIVES", "COUTEAUX", "MESSER", "COLTELLI", "CUCHILLOS", "ナイフ")),
    ("throwing", 0x80, "both", ("THROWING WEAPONS", "ARMES DE JET", "WURFWAFFEN", "ARMI DA LANCIO", "ARMAS ARROJADIZAS", "投擲武器")),
    ("traps", 0x100, "both", ("TRAPS", "PIÈGES", "FALLEN", "TRAPPOLE", "TRAMPAS", "トラップ")),
    ("equipment", 0x600, "both", ("EQUIPMENT", "ÉQUIPEMENT", "AUSRÜSTUNG", "EQUIPAGGIAMENTO", "EQUIPO", "装備")),
    ("stealth", 0x800, "plus", ("STEALTH", "CAMOUFLAGE OPTIQUE", "TARNUNG", "MIMETIZZAZIONE", "CAMUFLAJE", "ステルス")),
]
for wkey, wbit, wgames, wlabel in WEAPONS:
    SETTINGS.append(dict(key="w_" + wkey, section="weapons", games=wgames, type="choice", default=0, decoded=True, seen=True, values=ALLOW, steps=YES_FIRST,
                         where="weapon / item word +0x25C bit 0x%X%s: PROHIBITED = set" % (wbit, " (two bits)" if wbit == 0x600 else ""), label=wlabel,
                         help=_h("Whether this kind may be used in the game. The dolls choose their weapons within the same limits.",
                                 "Autorise ou non ce type d'arme. Les dolls choisissent leurs armes dans les mêmes limites.",
                                 "Ob diese Art im Spiel erlaubt ist. Die Dolls wählen ihre Waffen in denselben Grenzen.",
                                 "Se questo tipo è consentito. I doll scelgono le armi negli stessi limiti.",
                                 "Si este tipo está permitido. Los dolls eligen sus armas con los mismos límites.",
                                 "この種類を使えるか。DOLL も同じ制限の中で武器を選びます。")))

# ---- the presets (Select Detailed Settings): the rows each one writes; CUSTOMIZE (3) writes
# none. Rows a preset does not name keep their value (the game keeps them too). FIRST BATTLE: flags 0x00A24100,
# round times 10 minutes (SHOOTING RANGE 5), TDM 30 tickets, wins 1. MOCK BATTLE: 0x00A2D100 (the server's default
# 0xD1A2), TDM 20 tickets, CM+ and TCM 5 minutes, wins 3. REAL BATTLE: 0x002ED000 (REAL COMBAT, friendly fire, no
# unique character, no damage revision), DM and TDM 5 minutes, TDM 15 tickets, wins 2. Fulton and white flag YES in all.
_FLAGS = {  # mode index (0 RC, 1 VR), then YES = 1 rows
    0: dict(mode=1, ff=0, idle_eject=0, auto_balance=1, tk_eject=0, unique=1, member_change=1, damage_rev=1),
    1: dict(mode=1, ff=1, idle_eject=1, auto_balance=1, tk_eject=0, unique=1, member_change=1, damage_rev=1),
    2: dict(mode=0, ff=1, idle_eject=1, auto_balance=1, tk_eject=0, unique=0, member_change=1, damage_rev=0),
}
PRESETS = {
    0: dict(_FLAGS[0], dm_time=10, tdm_time=10, cap_time=10, tcap_time=10, range_time=5, tdm_tickets=30, tdm_win=1, tcap_win=1, range_win=1, fulton=1, white_flag=1),
    1: dict(_FLAGS[1], tdm_tickets=20, cap_time=5, tcap_time=5, tdm_win=3, tcap_win=3, range_win=3, fulton=1, white_flag=1),
    2: dict(_FLAGS[2], dm_time=5, tdm_time=5, tdm_tickets=15, tdm_win=2, tcap_win=2, range_win=2, fulton=1, white_flag=1),
}

# MPO (classic): its 29 Customize rows were each changed alone on MPO EU and read back; every one writes the same field
# or bit as its MPO+ twin. True: the page shows no "MPO+ MAP" tag.
MPO_MAPPED = True  # all 29 MPO Customize rows checked in the game on MPO EU (RE session 5)
