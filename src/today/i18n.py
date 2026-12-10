"""English and Brazilian Portuguese UI strings, picked per request.

The language comes from the `today_lang` cookie (set by the PT/EN switch) or, failing that, from the browser's
`Accept-Language`. Day and month names live here instead of `strftime("%A")`, which depends on the locales
installed in the container.
"""

from datetime import date, datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from starlette.routing import Match

LANGS = ("en", "pt")
DEFAULT_LANG = "en"
HTML_LANG = {"en": "en", "pt": "pt-BR"}
LANG_COOKIE = "today_lang"
LANG_COOKIE_MAX_AGE = 365 * 24 * 3600

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "badge_today": "TODAY",
        "sign_out": "SIGN OUT",
        "section_late": "LATE",
        "section_today": "TODAY",
        "section_next": "NEXT {n} DAYS",
        "pill_late": "LATE",
        "pill_next": "NEXT",
        "status_on_time": "ON TIME",
        "status_done": "DONE",
        "empty_today": "Nothing else today.",
        "empty_week": "Clear week.",
        "label_what": "What",
        "label_when": "When",
        "placeholder_title": "review chapter 3",
        "add": "ADD",
        "mark_done": "Mark {title} as finished",
        "reopen": "Reopen {title}",
        "error_title_required": "Title is required.",
        "error_title_too_long": "Title is too long (200 characters max).",
        "error_pick_date": "Pick a date and time.",
        "sign_in_title": "Sign in",
        "passphrase": "PASSPHRASE",
        "sign_in": "SIGN IN",
        "error_wrong_passphrase": "Wrong passphrase.",
        "error_too_many_attempts": "Too many attempts. Try again in a few minutes.",
        "capture_label": "What should I remind you of?",
        "capture_placeholder": "exam on the 20th, call the bank tomorrow 9am",
        "capture_send": "Send",
        "mic_hold": "Hold to talk",
        "mic_recording": "Recording… release to send.",
        "mic_understanding": "Understanding…",
        "mic_too_short": "Hold the button while you talk.",
        "mic_denied": "Microphone blocked. Allow it in Settings › Safari › Microphone.",
        "review_title": "CHECK AND CREATE",
        "reminders_label": "REMINDERS",
        "no_reminders": "No reminders.",
        "confirm": "CREATE",
        "discard": "DISCARD",
        "manual": "ADD MANUALLY",
        "capture_failed": "Couldn't understand that. Try again or add it manually.",
        "capture_empty": "Type or say something first.",
        "capture_nothing": "Didn't find anything to remind you of.",
        "capture_audio_too_large": "Recording too long. Keep it under a minute.",
        "capture_not_audio": "That file is not audio.",
        "tab_routine": "ROUTINE",
        "tab_today": "TODAY",
        "tab_calendar": "CALENDAR",
        "nav_label": "Sections",
        "back": "BACK",
        "show_more": "SHOW MORE ({n})",
        "days_choice": "Show the next {n} days",
        "prev_month": "Previous month",
        "next_month": "Next month",
        "month_items": "{n} ITEMS",
        "pick_day": "Tap a day to see its items.",
        "day_empty": "Nothing on this day.",
        "legend_items": "ITEMS",
        "legend_late": "LATE",
        "legend_today": "TODAY",
        "push_devices_one": "Notifications on · 1 device",
        "push_devices_many": "Notifications on · {n} devices",
        "push_last": "last sent {time}",
        "push_off": "No device gets notifications yet.",
        "push_enable": "TURN ON NOTIFICATIONS",
        "push_test": "SEND TEST",
        "push_test_sent": "Sent to {n} device(s).",
        "push_test_none": "No device has notifications on.",
        "push_error": "A delivery failed recently. If nothing arrives, turn notifications on again.",
        "push_install_hint": (
            "On iPhone, add the app to the Home Screen (Share › Add to Home Screen) to get notifications."
        ),
        "push_denied": "Notifications are blocked. Allow them in Settings › Notifications › today.",
        "tab_notes": "NOTES",
        "notes_title": "NOTES",
        "notes_count": "{n} NOTES",
        "tab_projects": "PROJECTS",
        "tab_studies": "STUDIES",
        "studies_title": "STUDIES",
        "studies_hint": "Courses, certifications and books in progress, with their goals.",
        "studies_empty": "No study tracks yet.",
        "study_name": "Name (e.g. AWS MLA-C02)",
        "study_key": "Key (e.g. MC)",
        "study_kind": "Kind",
        "study_target": "Target date",
        "study_create": "CREATE",
        "study_invalid": "Give a name, a kind and a key of up to 16 letters, digits, - or _.",
        "study_key_taken": "That key is already used by another track.",
        "study_kind_course": "COURSE",
        "study_kind_certification": "CERTIFICATION",
        "study_kind_book": "BOOK",
        "study_status_active": "ACTIVE",
        "study_status_paused": "PAUSED",
        "study_status_done": "DONE",
        "study_status_dropped": "DROPPED",
        "study_set_active": "RESUME",
        "study_set_paused": "PAUSE",
        "study_set_done": "DONE",
        "study_set_dropped": "DROP",
        "study_days_left": "{n} DAYS LEFT",
        "study_today": "TODAY",
        "study_closed": "CLOSED",
        "study_domains": "DOMAINS",
        "study_open": "TO DO",
        "study_done": "DONE",
        "study_attempts": "PRACTICE EXAMS",
        "study_no_attempts": "No practice exam yet.",
        "study_add_attempt": "Add practice exam",
        "study_attempt_source": "Which exam (e.g. Official Pretest)",
        "study_attempt_date": "Date",
        "study_correct": "Correct",
        "study_total": "Total",
        "study_domain_short": "D{code}",
        "study_save": "SAVE",
        "study_attempt_invalid": "Check the fields: name, date, correct ≤ total, and domains as 3/5.",
        "study_notebook": "ERROR NOTEBOOK",
        "study_no_errors": "No errors here.",
        "study_add_error": "Add error",
        "study_origin": "Where (e.g. Pretest)",
        "study_task": "Task (e.g. 4.2)",
        "study_rule": "Rule for the exam",
        "study_error_invalid": "Fill where, the task (one of the track's domains) and the rule.",
        "study_show_pending": "only not reviewed",
        "study_show_all": "show all",
        "study_review": "REVIEWED",
        "study_unreview": "REVIEW AGAIN",
        "study_details": "details",
        "study_scenario": "Scenario:",
        "study_skill": "Skill:",
        "study_same_name_updates": "Saving with the same name updates that practice exam.",
        "study_keywords": "Keywords:",
        "study_chosen": "I chose:",
        "study_correct_answer": "Correct:",
        "study_others_why": "Why not the others:",
        "study_type_knowledge": "knowledge",
        "study_type_reading": "reading",
        "study_type_trap": "trap",
        "study_type_unset": "no type",
        "projects_title": "PROJECTS",
        "project_name": "Project name",
        "project_idea": "IDEA",
        "project_idea_placeholder": "Idea (optional): what you want to build, with which stack, in how long. "
        "It is compared with your profile and the gaps of the jobs.",
        "project_invalid": "Give the project a name (the idea, if any, up to 5000 characters).",
        "project_reevaluate": "EVALUATE AGAIN",
        "project_evaluating": "Evaluating… this can take a minute.",
        "project_pending": "Evaluation pending: the analyst did not answer. Try again in a while.",
        "project_unavailable": "Evaluation unavailable: ANALYST is not configured.",
        "project_covers": "COVERS",
        "project_already_shown": "ALREADY SHOWN",
        "project_missing": "MISSING",
        "project_suggestions": "SCOPE SUGGESTIONS",
        "project_status_idea": "IDEA",
        "project_status_active": "ACTIVE",
        "project_status_done": "DONE",
        "project_status_dropped": "DROPPED",
        "project_set_active": "START",
        "project_set_done": "DONE",
        "project_set_dropped": "DROP",
        "project_delete": "DELETE PROJECT",
        "project_delete_confirm": 'Delete "{name}" and its {n} cards? This cannot be undone.',
        "project_new": "New project",
        "project_create": "CREATE",
        "project_board": "BOARD",
        "project_about": "ABOUT",
        "projects_closed": "CLOSED PROJECTS",
        "cards_stage_backlog": "BACKLOG",
        "cards_stage_doing": "IN PROGRESS",
        "cards_stage_done": "DONE",
        "cards_new": "New cards, one per line",
        "cards_placeholder": "New card. A pasted list makes one card per line.",
        "cards_add": "ADD",
        "cards_add_to": "New card in {stage}",
        "cards_invalid": "Write 1 to 100 lines of up to 500 characters, and up to 10 tags of up to 30.",
        "tags_all": "all",
        "card_title": "TITLE",
        "card_description": "DESCRIPTION",
        "card_tags": "Tags, separated by commas",
        "card_close": "Close",
        "card_to_top": "TO THE TOP",
        "card_save_and_move": "SAVE AND MOVE TO",
        "card_invalid": "Title: 1 to 500 characters. Description: up to 5000. Up to 10 tags of up to 30.",
        "card_discard_confirm": "Discard the text you have not saved?",
        "project_idea_invalid": "Describe the idea (up to 5000 characters).",
        "project_evaluation": "IDEA EVALUATION",
        "card_save": "SAVE",
        "card_delete": "DELETE",
        "card_delete_confirm": "Delete this card?",
        "tab_jobs": "JOBS",
        "jobs_title": "JOBS",
        "view_review": "TO REVIEW",
        "view_interested": "INTERESTED",
        "view_applied": "APPLIED",
        "view_later": "AFTER THE MOVE",
        "view_dismissed": "DISMISSED",
        "view_low": "LOW SCORE",
        "view_closed": "CLOSED",
        "pill_closed": "CLOSED",
        "jobs_views": "Job views",
        "jobs_queued": "{n} waiting for analysis",
        "jobs_empty": "Nothing here yet.",
        "job_pick": "Pick a job on the list.",
        "job_queued_detail": "Still waiting for analysis.",
        "job_failed_detail": "The analysis of this job failed.",
        "job_open": "OPEN JOB ↗",
        "job_meets": "YOU HAVE",
        "job_gaps": "GAPS",
        "job_required": "required",
        "job_nice": "nice to have",
        "job_company": "COMPANY",
        "job_score": "SCORE",
        "action_interested": "INTERESTED",
        "action_dismissed": "DISMISS",
        "action_applied": "APPLIED",
        "pill_remote": "REMOTE",
        "pill_hybrid": "HYBRID",
        "pill_onsite": "ON-SITE",
        "pill_target": "★ TARGET",
        "pill_intern": "INTERNSHIP",
        "pill_after_move": "AFTER MOVE",
        "seniority_intern": "Internship",
        "seniority_junior": "Junior",
        "seniority_mid": "Mid-level",
        "seniority_senior": "Senior",
        "seniority_staff_plus": "Staff+",
        "seniority_unknown": "Seniority not stated",
        "notes_empty": "No notes yet.",
        "note_new": "New note",
        "note_placeholder": "Anything: ideas, lists, things to remember someday.",
        "note_save": "SAVE",
        "note_edit": "EDIT",
        "note_cancel": "CANCEL",
        "note_pin": "PIN",
        "note_unpin": "UNPIN",
        "note_pinned": "PINNED",
        "note_delete": "DELETE",
        "note_delete_confirm": "Delete this note?",
        "note_edited": "edited {when}",
        "note_invalid": "Write something (up to 5000 characters).",
        "switch_lang": "PT",
        "switch_lang_label": "Ver em português",
    },
    "pt": {
        "badge_today": "HOJE",
        "sign_out": "SAIR",
        "section_late": "ATRASADOS",
        "section_today": "HOJE",
        "section_next": "PRÓXIMOS {n} DIAS",
        "pill_late": "ATRASADO",
        "pill_next": "PRÓXIMO",
        "status_on_time": "NO HORÁRIO",
        "status_done": "FEITO",
        "empty_today": "Nada mais hoje.",
        "empty_week": "Semana livre.",
        "label_what": "O quê",
        "label_when": "Quando",
        "placeholder_title": "revisar o capítulo 3",
        "add": "CRIAR",
        "mark_done": "Marcar {title} como feito",
        "reopen": "Reabrir {title}",
        "error_title_required": "O título é obrigatório.",
        "error_title_too_long": "O título é longo demais (máximo de 200 caracteres).",
        "error_pick_date": "Escolha data e hora.",
        "sign_in_title": "Entrar",
        "passphrase": "SENHA",
        "sign_in": "ENTRAR",
        "error_wrong_passphrase": "Senha incorreta.",
        "error_too_many_attempts": "Muitas tentativas. Tente de novo em alguns minutos.",
        "capture_label": "Do que devo te lembrar?",
        "capture_placeholder": "prova dia 20, ligar pro banco amanhã às 9",
        "capture_send": "Enviar",
        "mic_hold": "Segure para falar",
        "mic_recording": "Gravando… solte para enviar.",
        "mic_understanding": "Entendendo…",
        "mic_too_short": "Segure o botão enquanto fala.",
        "mic_denied": "Microfone bloqueado. Libere em Ajustes › Safari › Microfone.",
        "review_title": "CONFIRA E CRIE",
        "reminders_label": "LEMBRETES",
        "no_reminders": "Sem lembretes.",
        "confirm": "CRIAR",
        "discard": "DESCARTAR",
        "manual": "ADICIONAR MANUALMENTE",
        "capture_failed": "Não entendi. Tente de novo ou adicione manualmente.",
        "capture_empty": "Digite ou fale algo primeiro.",
        "capture_nothing": "Não encontrei nada para lembrar.",
        "capture_audio_too_large": "Gravação longa demais. Fale em menos de um minuto.",
        "capture_not_audio": "Esse arquivo não é áudio.",
        "tab_routine": "ROTINA",
        "tab_today": "HOJE",
        "tab_calendar": "CALENDÁRIO",
        "nav_label": "Seções",
        "back": "VOLTAR",
        "show_more": "VER MAIS ({n})",
        "days_choice": "Mostrar os próximos {n} dias",
        "prev_month": "Mês anterior",
        "next_month": "Próximo mês",
        "month_items": "{n} ITENS",
        "pick_day": "Toque num dia para ver os itens.",
        "day_empty": "Nada neste dia.",
        "legend_items": "ITENS",
        "legend_late": "ATRASADO",
        "legend_today": "HOJE",
        "push_devices_one": "Notificações ativas · 1 aparelho",
        "push_devices_many": "Notificações ativas · {n} aparelhos",
        "push_last": "último envio {time}",
        "push_off": "Nenhum aparelho recebe notificações ainda.",
        "push_enable": "Ativar notificações",
        "push_test": "ENVIAR TESTE",
        "push_test_sent": "Enviado para {n} aparelho(s).",
        "push_test_none": "Nenhum aparelho com notificações ativas.",
        "push_error": "Um envio falhou há pouco. Se nada chegar, ative as notificações de novo.",
        "push_install_hint": (
            "No iPhone, adicione o app à Tela de Início (Compartilhar › Adicionar à Tela de Início) "
            "para receber notificações."
        ),
        "push_denied": "Notificações bloqueadas. Libere em Ajustes › Notificações › today.",
        "tab_notes": "ANOTAÇÕES",
        "notes_title": "ANOTAÇÕES",
        "notes_count": "{n} ANOTAÇÕES",
        "tab_projects": "PROJETOS",
        "tab_studies": "ESTUDOS",
        "studies_title": "ESTUDOS",
        "studies_hint": "Cursos, certificações e livros em andamento, com suas metas.",
        "studies_empty": "Nenhuma trilha de estudo ainda.",
        "study_name": "Nome (ex.: AWS MLA-C02)",
        "study_key": "Chave (ex.: MC)",
        "study_kind": "Tipo",
        "study_target": "Data-alvo",
        "study_create": "CRIAR",
        "study_invalid": "Dê um nome, um tipo e uma chave de até 16 letras, números, - ou _.",
        "study_key_taken": "Essa chave já é usada por outra trilha.",
        "study_kind_course": "CURSO",
        "study_kind_certification": "CERTIFICAÇÃO",
        "study_kind_book": "LIVRO",
        "study_status_active": "ATIVA",
        "study_status_paused": "PAUSADA",
        "study_status_done": "CONCLUÍDA",
        "study_status_dropped": "ABANDONADA",
        "study_set_active": "RETOMAR",
        "study_set_paused": "PAUSAR",
        "study_set_done": "CONCLUIR",
        "study_set_dropped": "ABANDONAR",
        "study_days_left": "FALTAM {n} DIAS",
        "study_today": "HOJE",
        "study_closed": "ENCERRADA",
        "study_domains": "DOMÍNIOS",
        "study_open": "A FAZER",
        "study_done": "FEITO",
        "study_attempts": "SIMULADOS",
        "study_no_attempts": "Nenhum simulado ainda.",
        "study_add_attempt": "Registrar simulado",
        "study_attempt_source": "Qual simulado (ex.: Official Pretest)",
        "study_attempt_date": "Data",
        "study_correct": "Acertos",
        "study_total": "Total",
        "study_domain_short": "D{code}",
        "study_save": "SALVAR",
        "study_attempt_invalid": "Confira os campos: nome, data, acertos ≤ total e domínios como 3/5.",
        "study_notebook": "CADERNO DE ERROS",
        "study_no_errors": "Nenhum erro aqui.",
        "study_add_error": "Registrar erro",
        "study_origin": "Onde (ex.: Pretest)",
        "study_task": "Task (ex.: 4.2)",
        "study_rule": "Regra para a prova",
        "study_error_invalid": "Preencha onde, a task (de um domínio da trilha) e a regra.",
        "study_show_pending": "só não revisados",
        "study_show_all": "mostrar todos",
        "study_review": "REVISADO",
        "study_unreview": "REVISAR DE NOVO",
        "study_details": "detalhes",
        "study_scenario": "Cenário:",
        "study_skill": "Skill:",
        "study_same_name_updates": "Salvar com o mesmo nome atualiza esse simulado.",
        "study_keywords": "Palavras-chave:",
        "study_chosen": "Marquei:",
        "study_correct_answer": "Certa:",
        "study_others_why": "Por que não as outras:",
        "study_type_knowledge": "conhecimento",
        "study_type_reading": "leitura",
        "study_type_trap": "pegadinha",
        "study_type_unset": "sem tipo",
        "projects_title": "PROJETOS",
        "project_name": "Nome do projeto",
        "project_idea": "IDEIA",
        "project_idea_placeholder": "Ideia (opcional): o que você quer construir, com que stack, em quanto "
        "tempo. Ela é comparada com o seu perfil e as lacunas das vagas.",
        "project_invalid": "Dê um nome ao projeto (a ideia, se houver, até 5000 caracteres).",
        "project_reevaluate": "AVALIAR DE NOVO",
        "project_evaluating": "Avaliando… pode levar um minuto.",
        "project_pending": "Avaliação pendente: o analista não respondeu. Tente de novo daqui a pouco.",
        "project_unavailable": "Avaliação indisponível: ANALYST não está configurado.",
        "project_covers": "COBRE",
        "project_already_shown": "JÁ MOSTRADO",
        "project_missing": "FALTA",
        "project_suggestions": "SUGESTÕES DE ESCOPO",
        "project_status_idea": "IDEIA",
        "project_status_active": "EM ANDAMENTO",
        "project_status_done": "CONCLUÍDO",
        "project_status_dropped": "ABANDONADO",
        "project_set_active": "COMEÇAR",
        "project_set_done": "CONCLUIR",
        "project_set_dropped": "ABANDONAR",
        "project_delete": "APAGAR PROJETO",
        "project_delete_confirm": 'Apagar "{name}" e os {n} cards dele? Não dá para desfazer.',
        "project_new": "Novo projeto",
        "project_create": "CRIAR",
        "project_board": "BOARD",
        "project_about": "SOBRE",
        "projects_closed": "PROJETOS ENCERRADOS",
        "cards_stage_backlog": "BACKLOG",
        "cards_stage_doing": "EM IMPLEMENTAÇÃO",
        "cards_stage_done": "FEITOS",
        "cards_new": "Novos cards, um por linha",
        "cards_placeholder": "Novo card. Uma lista colada vira um card por linha.",
        "cards_add": "ADICIONAR",
        "cards_add_to": "Novo card em {stage}",
        "cards_invalid": "Escreva de 1 a 100 linhas com até 500 caracteres, e até 10 tags com até 30.",
        "tags_all": "todas",
        "card_title": "TÍTULO",
        "card_description": "DESCRIÇÃO",
        "card_tags": "Tags, separadas por vírgula",
        "card_close": "Fechar",
        "card_to_top": "PARA O TOPO",
        "card_save_and_move": "SALVAR E MOVER PARA",
        "card_invalid": "Título: de 1 a 500 caracteres. Descrição: até 5000. Até 10 tags com até 30.",
        "card_discard_confirm": "Descartar o texto que você não salvou?",
        "project_idea_invalid": "Descreva a ideia (até 5000 caracteres).",
        "project_evaluation": "AVALIAÇÃO DA IDEIA",
        "card_save": "SALVAR",
        "card_delete": "APAGAR",
        "card_delete_confirm": "Apagar este card?",
        "tab_jobs": "VAGAS",
        "jobs_title": "VAGAS",
        "view_review": "PARA AVALIAR",
        "view_interested": "INTERESSA",
        "view_applied": "APLIQUEI",
        "view_later": "DEPOIS DA MUDANÇA",
        "view_dismissed": "DESCARTADAS",
        "view_low": "NOTA BAIXA",
        "view_closed": "ENCERRADAS",
        "pill_closed": "ENCERRADA",
        "jobs_views": "Filtros de vagas",
        "jobs_queued": "{n} na fila de análise",
        "jobs_empty": "Nada aqui por enquanto.",
        "job_pick": "Escolha uma vaga na lista.",
        "job_queued_detail": "Ainda na fila de análise.",
        "job_failed_detail": "A análise desta vaga falhou.",
        "job_open": "ABRIR VAGA ↗",
        "job_meets": "VOCÊ TEM",
        "job_gaps": "LACUNAS",
        "job_required": "obrigatória",
        "job_nice": "diferencial",
        "job_company": "EMPRESA",
        "job_score": "NOTA",
        "action_interested": "INTERESSA",
        "action_dismissed": "DESCARTAR",
        "action_applied": "APLIQUEI",
        "pill_remote": "REMOTO",
        "pill_hybrid": "HÍBRIDO",
        "pill_onsite": "PRESENCIAL",
        "pill_target": "★ ALVO",
        "pill_intern": "ESTÁGIO",
        "pill_after_move": "DEPOIS",
        "seniority_intern": "Estágio",
        "seniority_junior": "Júnior",
        "seniority_mid": "Pleno",
        "seniority_senior": "Sênior",
        "seniority_staff_plus": "Staff+",
        "seniority_unknown": "Senioridade não informada",
        "notes_empty": "Nenhuma anotação ainda.",
        "note_new": "Nova anotação",
        "note_placeholder": "Qualquer coisa: ideias, listas, coisas para lembrar algum dia.",
        "note_save": "SALVAR",
        "note_edit": "EDITAR",
        "note_cancel": "CANCELAR",
        "note_pin": "FIXAR",
        "note_unpin": "DESAFIXAR",
        "note_pinned": "FIXADA",
        "note_delete": "APAGAR",
        "note_delete_confirm": "Apagar esta anotação?",
        "note_edited": "editada {when}",
        "note_invalid": "Escreva algo (até 5000 caracteres).",
        "switch_lang": "EN",
        "switch_lang_label": "View in English",
    },
}

WEEKDAYS_LONG = {
    "en": ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY"],
    "pt": ["SEGUNDA", "TERÇA", "QUARTA", "QUINTA", "SEXTA", "SÁBADO", "DOMINGO"],
}
WEEKDAYS_SHORT = {
    "en": ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"],
    "pt": ["SEG", "TER", "QUA", "QUI", "SEX", "SÁB", "DOM"],
}
MONTHS_LONG = {
    "en": [
        "JANUARY",
        "FEBRUARY",
        "MARCH",
        "APRIL",
        "MAY",
        "JUNE",
        "JULY",
        "AUGUST",
        "SEPTEMBER",
        "OCTOBER",
        "NOVEMBER",
        "DECEMBER",
    ],
    "pt": [
        "JANEIRO",
        "FEVEREIRO",
        "MARÇO",
        "ABRIL",
        "MAIO",
        "JUNHO",
        "JULHO",
        "AGOSTO",
        "SETEMBRO",
        "OUTUBRO",
        "NOVEMBRO",
        "DEZEMBRO",
    ],
}
MONTHS_SHORT = {
    "en": ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"],
    "pt": ["JAN", "FEV", "MAR", "ABR", "MAI", "JUN", "JUL", "AGO", "SET", "OUT", "NOV", "DEZ"],
}


def pick_lang(cookie: str | None, accept_language: str | None) -> str:
    """Cookie first; else the supported language with the highest `q` in Accept-Language; else English."""
    if cookie in LANGS:
        return cookie
    best, best_q = DEFAULT_LANG, -1.0
    for part in (accept_language or "").split(","):
        tag, _, params = part.strip().partition(";")
        primary = tag.split("-")[0].strip().lower()
        if primary not in LANGS:
            continue
        q = 1.0
        if params.strip().startswith("q="):
            try:
                q = float(params.strip()[2:])
            except ValueError:
                continue
        if q > best_q:
            best, best_q = primary, q
    return best


def weekday_long(dt: datetime, lang: str) -> str:
    return WEEKDAYS_LONG[lang][dt.weekday()]


def month_short(dt: datetime, lang: str) -> str:
    return MONTHS_SHORT[lang][dt.month - 1]


def month_long(d: date, lang: str) -> str:
    return MONTHS_LONG[lang][d.month - 1]


def weekday_short(d: date, lang: str) -> str:
    return WEEKDAYS_SHORT[lang][d.weekday()]


def day_label(dt: datetime, lang: str) -> str:
    return f"{WEEKDAYS_SHORT[lang][dt.weekday()]} {dt.day:02d}"


def request_lang(request: Request) -> str:
    return pick_lang(request.cookies.get(LANG_COOKIE), request.headers.get("accept-language"))


def i18n_context(request: Request) -> dict:
    """Jinja context processor: `t(key, **fields)`, the language, and date helpers in the user's zone."""
    lang = request_lang(request)
    tz: ZoneInfo = request.app.state.settings.tz
    strings = STRINGS[lang]

    def t(key: str, **fields: str) -> str:
        return strings[key].format(**fields) if fields else strings[key]

    return {
        "t": t,
        "lang": lang,
        "html_lang": HTML_LANG[lang],
        "weekday_long": lambda dt: weekday_long(dt.astimezone(tz), lang),
        "month_short": lambda dt: month_short(dt.astimezone(tz), lang),
        "day_label": lambda dt: day_label(dt.astimezone(tz), lang),
        "month_long": lambda d: month_long(d, lang),
        "stamp": lambda dt: (
            f"{dt.astimezone(tz):%d} {MONTHS_SHORT[lang][dt.astimezone(tz).month - 1]} · "
            f"{dt.astimezone(tz):%H:%M}"
        ),
        "weekday_short": lambda d: weekday_short(d, lang),
        "weekday_headers": WEEKDAYS_SHORT[lang],
        "date_heading": lambda d: f"{weekday_short(d, lang)} {d.day:02d} {MONTHS_SHORT[lang][d.month - 1]}",
    }


router = APIRouter()


def _page_for(request: Request, path: str) -> str:
    """`path` or its closest parent that opens with GET: a rejected form leaves a POST-only URL behind."""
    while path != "/":
        scope = {**request.scope, "method": "GET", "path": path}
        if any(route.matches(scope)[0] == Match.FULL for route in request.app.routes):
            return path
        path = path.rpartition("/")[0] or "/"
    return path


@router.get("/lang/{code}")
def switch_lang(request: Request, code: str) -> RedirectResponse:
    if code not in LANGS:
        raise HTTPException(status_code=404)
    # Go back to the page the switch was clicked on, but only on this site (no open redirect).
    referer = urlsplit(request.headers.get("referer", ""))
    same_site = referer.netloc == request.url.netloc and referer.path.startswith("/")
    target = _page_for(request, referer.path) if same_site else "/"
    if referer.query and target == referer.path:
        target += f"?{referer.query}"
    response = RedirectResponse(target, status_code=303)
    response.set_cookie(
        LANG_COOKIE,
        code,
        max_age=LANG_COOKIE_MAX_AGE,
        httponly=True,
        secure=request.app.state.settings.cookie_secure,
        samesite="lax",
    )
    return response
