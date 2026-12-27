"""Vietnamese text for Qt's built-in dialog and editing controls."""
from PySide6.QtCore import QTranslator


class VietnameseTranslator(QTranslator):
    _TEXT = {
        "OK": "Đồng ý", "Save": "Lưu", "Save All": "Lưu tất cả", "Open": "Mở",
        "Cancel": "Hủy", "Close": "Đóng", "Yes": "Có", "Yes to All": "Có, tất cả",
        "No": "Không", "No to All": "Không, tất cả", "Abort": "Dừng",
        "Retry": "Thử lại", "Ignore": "Bỏ qua", "Apply": "Áp dụng", "Reset": "Đặt lại",
        "Restore Defaults": "Khôi phục mặc định", "Help": "Trợ giúp", "Discard": "Bỏ thay đổi",
        "Undo": "Hoàn tác", "Redo": "Làm lại", "Cut": "Cắt", "Copy": "Sao chép",
        "Paste": "Dán", "Delete": "Xóa", "Select All": "Chọn tất cả",
    }

    def isEmpty(self):
        return False

    def translate(self, context, sourceText, disambiguation=None, n=-1):
        if context in {"QPlatformTheme", "QDialogButtonBox", "QMessageBox", "QLineEdit", "QWidgetTextControl"}:
            return self._TEXT.get(sourceText.replace("&", ""), "")
        return ""
