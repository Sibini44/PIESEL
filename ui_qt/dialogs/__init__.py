"""Okienka dialogowe PIESEL - pakiet podzielony tematycznie.

Stare importy (`from .dialogs import SaleDialog`) dzialaja bez zmian - ten plik
wyeksportowal wszystkie nazwy z modulow."""

from ._common import (
    BaseDialog,
    CollapsibleSection,
    _ERROR_FIELD_STYLE,
    _NEG_COLOR,
    _POS_COLOR,
    _add_delete_shortcut,
    _item,
    _pnl_color,
    _save_cancel_buttons,
    _style_table,
    ask_number,
    ask_text,
    ask_yes_no,
)  # noqa: F401
from .items import (
    ItemDialog,
    ProductionOrderDialog,
    RecipeDialog,
)  # noqa: F401
from .sales import (
    ClientDialog,
    ContactDialog,
    DueDateDialog,
    PaymentDialog,
    PriceDialog,
    RealizeOrderDialog,
    SaleDialog,
)  # noqa: F401
from .purchasing import (
    PurchaseDialog,
    RestockDialog,
)  # noqa: F401
from .appearance import (
    COLOR_FIELDS,
    COLOR_GROUPS,
    ColorSwatchButton,
    ThemeAdminDialog,
    _MiniPreview,
)  # noqa: F401
from .system import (
    AboutDialog,
    BackupDialog,
    ExportDialog,
    NotificationHistoryDialog,
    ReportDialog,
    UpdateDialog,
)  # noqa: F401
from .quests import (
    QuestDialog,
    QuestTab,
)  # noqa: F401
from .treasury import (
    AccountDialog,
    TransactionDialog,
    TreasuryAccountsDialog,
    TreasuryTab,
    TreasuryTransactionsDialog,
    new_account,
    new_transaction,
)  # noqa: F401
from .portfolio import (
    AssetDialog,
    PortfolioManageDialog,
    PortfolioTab,
)  # noqa: F401
