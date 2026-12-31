# The five added languages for strings_kick.py. Columns: key, pt-BR, ru, ko, zh-Hans, zh-Hant.
ROWS = [
("b_kick_now", "EXPULSAR JÁ", "КИК СРАЗУ", "즉시 추방", "立即踢出", "立即踢出"),
("h_kick_cover", "O bot host vai primeiro para um abrigo, 12 segundos no máximo.", "Бот-хост сначала уходит в укрытие, не дольше 12 секунд.", "호스트 봇이 먼저 엄폐합니다(최대 12초).", "主机机器人会先找掩护，最多 12 秒。", "主機機器人會先找掩護，最多 12 秒。"),
("h_kick_now", "Para um caso urgente: o bot host expulsa o jogador na hora, onde estiver, sem ir para um abrigo.", "Для срочных случаев: бот-хост исключает игрока сразу, там, где стоит, не уходя в укрытие.", "급한 경우용입니다. 호스트 봇이 엄폐하지 않고 그 자리에서 바로 플레이어를 추방합니다.", "紧急情况使用：主机机器人不找掩护，在原地立即踢出玩家。", "緊急情況使用：主機機器人不找掩護，在原地立即踢出玩家。"),
("kick_off_disc", "A expulsão ainda não está aberta no disco %s: ela abre quando uma expulsão for comprovada certa em uma partida.", "На диске %s исключение пока закрыто: оно откроется, когда в матче будет проверено, что исключён нужный игрок.", "디스크 %s에서는 아직 추방을 쓸 수 없습니다. 경기에서 올바르게 추방되는 것이 확인되면 열립니다.", "光盘 %s 上尚未开放踢出：在比赛中证实踢对人之后才会开放。", "光碟 %s 上尚未開放踢出：在比賽中證實踢對人之後才會開放。"),
("kick_off_mpo", "A expulsão ainda não é possível no primeiro MPO.", "В первой MPO исключение пока невозможно.", "첫 번째 MPO에서는 아직 추방할 수 없습니다.", "初代 MPO 中尚不能踢出玩家。", "初代 MPO 中尚不能踢出玩家。"),
("ev_kick_order", "Ordem dada para expulsar %s.", "Отдан приказ исключить %s.", "%s 추방 명령을 내렸습니다.", "已下令踢出 %s。", "已下令踢出 %s。"),
("ev_kick_result", "%s não foi expulso: %s.", "%s не исключён: %s.", "%s 은(는) 추방되지 않았습니다: %s.", "%s 未被踢出：%s。", "%s 未被踢出：%s。"),
("evk_voted_down", "os jogadores votaram contra", "игроки проголосовали против", "플레이어들이 반대 투표함", "玩家投票反对", "玩家投票反對"),
("evk_left", "o jogador saiu por conta própria", "игрок ушёл сам", "플레이어가 스스로 나감", "玩家自行离开", "玩家自行離開"),
("evk_failed", "ninguém foi expulso; o bot host tenta de novo, quatro vezes no máximo", "никто не исключён; бот-хост попробует снова, не больше четырёх раз", "아무도 추방되지 않음, 호스트 봇이 다시 시도함(최대 4번)", "没有人被踢出；主机机器人会再试，最多四次", "沒有人被踢出；主機機器人會再試，最多四次"),
("evk_given_up", "desistência: não está mais na sala, ou quatro tentativas feitas", "попытки прекращены: его уже нет в комнате или сделано четыре попытки", "포기함: 이미 방에 없거나 네 번 시도함", "已放弃：玩家已不在房间，或已尝试四次", "已放棄：玩家已不在房間，或已嘗試四次"),
("evk_refused", "a expulsão está desligada", "исключение отключено", "추방이 꺼져 있음", "踢出功能已关闭", "踢出功能已關閉"),
("evk_wrong_player", "outra pessoa foi expulsa; o bot host não expulsa mais ninguém até sua próxima sala", "исключён кто-то другой; бот-хост никого больше не исключает до следующей комнаты", "다른 플레이어가 추방됨, 호스트 봇은 다음 방까지 아무도 추방하지 않음", "踢错了人；主机机器人在下一个房间之前不再踢人", "踢錯了人；主機機器人在下一個房間之前不再踢人"),
("p_white_off", "SÓ LISTA BRANCA ainda não está aberta: abre quando for comprovada certa em uma partida. Os nomes já podem ser guardados.", "ТОЛЬКО БЕЛЫЙ СПИСОК пока закрыт: он откроется после проверки в матче. Имена можно сохранять уже сейчас.", "화이트리스트 전용은 아직 열려 있지 않습니다. 경기에서 올바르다고 확인되면 열립니다. 이름은 지금부터 저장할 수 있습니다.", "“仅限白名单”尚未开放：在比赛中证实无误后开放。现在就可以保存名字。", "「僅限白名單」尚未開放：在比賽中證實無誤後開放。現在就可以儲存名字。"),
("p_kicking", "Expulsando %s: pode levar até um minuto; o bot host tenta no máximo quatro vezes.", "Исключение %s: это может занять до минуты; бот-хост пробует не больше четырёх раз.", "%s 추방 중: 최대 1분쯤 걸릴 수 있습니다. 호스트 봇은 최대 네 번 시도합니다.", "正在踢出 %s：最多需要约一分钟；主机机器人最多尝试四次。", "正在踢出 %s：最多需要約一分鐘；主機機器人最多嘗試四次。"),
("p_players_round", "K / D e PONTOS contam a rodada em curso; um traço: o servidor não conhece o número.", "У / С и ОЧКИ считаются за текущий раунд; прочерк: сервер не знает числа.", "K / D와 점수는 진행 중인 라운드의 수입니다. '-'는 서버가 수를 모른다는 뜻입니다.", "杀 / 死 和得分为当前回合的数字；短横表示服务器不知道该数字。", "殺 / 死 和得分為目前回合的數字；短橫表示伺服器不知道該數字。"),
]
