"""What every new organisation starts with. All of it is editable in Settings."""
import uuid

from sqlalchemy.orm import Session

from app.models import MessageTemplate, OrgSettings, ReminderRule
from app.services.templating import variables_in

# offset in days relative to the due date -> template name
DEFAULT_RULES = [(-3, "payment_reminder_upcoming"), (0, "payment_reminder_due"),
                 (3, "payment_reminder_overdue"), (7, "payment_reminder_overdue"),
                 (15, "payment_reminder_overdue_firm"), (30, "payment_reminder_overdue_final")]

DEFAULT_TEMPLATES = {
    "payment_reminder_upcoming": {
        "en": "Hello {{customer_name}}, a friendly reminder from {{business_name}}: invoice {{invoice_number}} "
              "for {{amount}} is due on {{due_date}}.\nPay here: {{payment_link}}\nThank you!",
        "hi": "नमस्ते {{customer_name}}, {{business_name}} की ओर से याद दिला रहे हैं: बिल {{invoice_number}} "
              "की राशि {{amount}} की देय तिथि {{due_date}} है।\nभुगतान लिंक: {{payment_link}}\nधन्यवाद!",
    },
    "payment_reminder_due": {
        "en": "Hello {{customer_name}}, invoice {{invoice_number}} for {{amount}} from {{business_name}} is due "
              "today ({{due_date}}).\nPay here: {{payment_link}}\nPlease ignore if already paid.",
        "hi": "नमस्ते {{customer_name}}, {{business_name}} का बिल {{invoice_number}} ({{amount}}) आज "
              "({{due_date}}) देय है।\nभुगतान लिंक: {{payment_link}}\nयदि भुगतान हो चुका है तो कृपया अनदेखा करें।",
    },
    "payment_reminder_overdue": {
        "en": "Hello {{customer_name}}, invoice {{invoice_number}} for {{amount}} was due on {{due_date}} and is "
              "{{days_overdue}} days overdue. Please pay or reply with the date you will pay.\n"
              "Pay here: {{payment_link}}",
        "hi": "नमस्ते {{customer_name}}, बिल {{invoice_number}} ({{amount}}) {{due_date}} को देय था और "
              "{{days_overdue}} दिन से बकाया है। कृपया भुगतान करें या भुगतान की तारीख बताएं।\n"
              "भुगतान लिंक: {{payment_link}}",
    },
    "payment_reminder_overdue_firm": {
        "en": "Dear {{customer_name}}, invoice {{invoice_number}} for {{amount}} is now {{days_overdue}} days "
              "overdue. Kindly clear it at the earliest or let us know if there is any issue with the invoice.\n"
              "Pay here: {{payment_link}}\n- {{business_name}}",
        "hi": "प्रिय {{customer_name}}, बिल {{invoice_number}} ({{amount}}) अब {{days_overdue}} दिन से बकाया है। "
              "कृपया जल्द से जल्द भुगतान करें या बिल में कोई समस्या हो तो बताएं।\n"
              "भुगतान लिंक: {{payment_link}}\n- {{business_name}}",
    },
    "payment_reminder_overdue_final": {
        "en": "Dear {{customer_name}}, despite earlier reminders invoice {{invoice_number}} for {{amount}} "
              "remains unpaid ({{days_overdue}} days overdue). Please pay within 3 days or call us to discuss.\n"
              "Pay here: {{payment_link}}\n- {{business_name}}",
        "hi": "प्रिय {{customer_name}}, पिछले रिमाइंडर के बावजूद बिल {{invoice_number}} ({{amount}}) का "
              "भुगतान {{days_overdue}} दिन से बकाया है। कृपया 3 दिन में भुगतान करें या हमसे बात करें।\n"
              "भुगतान लिंक: {{payment_link}}\n- {{business_name}}",
    },
    # Free-form replies (only inside the 24h customer-service window)
    "reply_promise_ack": {
        "en": "Thank you {{customer_name}}. We have noted your payment commitment for invoice {{invoice_number}}.",
        "hi": "धन्यवाद {{customer_name}}। बिल {{invoice_number}} के भुगतान की आपकी तारीख हमने नोट कर ली है।",
    },
    "reply_question": {
        "en": "Hello {{customer_name}}, invoice {{invoice_number}} has {{amount}} outstanding, due on "
              "{{due_date}}.\nPay here: {{payment_link}}\nOur team will reply to anything else shortly.",
        "hi": "नमस्ते {{customer_name}}, बिल {{invoice_number}} पर {{amount}} बकाया है, देय तिथि {{due_date}}।\n"
              "भुगतान लिंक: {{payment_link}}\nबाकी सवालों का जवाब हमारी टीम जल्द देगी।",
    },
}


def seed_org(db: Session, org_id: uuid.UUID) -> None:
    db.add(OrgSettings(org_id=org_id))
    for offset, name in DEFAULT_RULES:
        db.add(ReminderRule(org_id=org_id, offset_days=offset, template_name=name))
    for name, langs in DEFAULT_TEMPLATES.items():
        for lang, body in langs.items():
            db.add(MessageTemplate(org_id=org_id, name=name, language=lang, body=body,
                                   wa_template_name=name if name.startswith("payment_") else None,
                                   wa_language_code=lang, param_order=variables_in(body)))
