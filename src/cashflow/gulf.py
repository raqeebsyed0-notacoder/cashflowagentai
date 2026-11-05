"""Gulf (KSA/UAE) Arabic draft message builder for the demo.

The payment step is intentionally left as an unresolved placeholder so the
demo never fabricates a real payment link.
"""

from __future__ import annotations

from datetime import date

__all__ = ["render_draft"]


def render_draft(invoice: "Invoice", today: date | None = None) -> str:
    """Build the Gulf Arabic draft for *invoice*, holding the placeholder."""
    from .models import Invoice

    today = today or date.today().strftime("%d %b %Y")
    if not isinstance(today, str):
        today = today.strftime("%d %b %Y")
    lines = [
        "السادة " + invoice.client + "،",
        "",
        "بتاريخ " + today
        + " وصلنا إشعار الفاتورة المستحقة رقم " + invoice.id
        + " من المزود " + invoice.supplier + "،",
        "التي أُحالت للتحصيل بتاريخ استحقاق " + invoice.due_date.isoformat()
        + "، والمبلغ الإجمالي " + invoice.base_amount.__str__() + " " + invoice.currency + ".",
        "",
        "نزودكم بخصم مبكر لسداد الفاتورة خلال " + str(invoice.days_overdue)
        + " أيام:",
        "الخصم المبكر " + invoice.discount_rate.__str__() + "، والمبلغ النهائي "
        + invoice.net_amount.__str__() + " " + invoice.currency + ".",
        "",
        "يمكنكم إتمام السداد خلال 24 ساعة عبر الرابط أدناه:",
        "{{PAYMENT_LINK}}",
        "",
        "شاكرين لكم تعاونكم،",
        "فريق إدارة المستحقات — " + invoice.supplier,
    ]
    return "\n".join(lines)
