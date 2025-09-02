import sys
import os
from datetime import datetime

from PySide6.QtCore import Qt, QSortFilterProxyModel, QDate
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLineEdit,
    QComboBox, QPushButton, QTableView, QMessageBox, QDialog, QLabel,
    QFormLayout, QTextEdit, QDateEdit, QDialogButtonBox, QToolBar, QFileDialog
)
from PySide6.QtSql import QSqlDatabase, QSqlQuery, QSqlTableModel

APP_NAME = "Sistema de Gerenciamento de Tarefas"
DB_FILE = "tarefas.db"

PRIORIDADES = ["Baixa", "Média", "Alta", "Crítica"]
STATUS = ["Pendente", "Em progresso", "Concluída"]


# ---------- Infra: Banco de Dados ----------

def ensure_database(db_path: str = DB_FILE):
    """Cria/abre o banco e garante a tabela."""
    db = QSqlDatabase.addDatabase("QSQLITE")
    db.setDatabaseName(db_path)
    if not db.open():
        raise RuntimeError("Não foi possível abrir/criar o banco de dados.")

    query = QSqlQuery()
    query.exec(
        """
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT,
            due_date TEXT,              -- ISO: YYYY-MM-DD
            priority TEXT NOT NULL,     -- Baixa/Média/Alta/Crítica
            status TEXT NOT NULL,       -- Pendente/Em progresso/Concluída
            created_at TEXT NOT NULL    -- ISO datetime
        )
        """
    )
    return db


# ---------- Diálogo de Criar/Editar ----------

class TaskDialog(QDialog):
    def __init__(self, parent=None, task: dict | None = None):
        super().__init__(parent)
        self.setWindowTitle("Tarefa")
        self.setModal(True)

        self.title_edit = QLineEdit()
        self.desc_edit = QTextEdit()
        self.date_edit = QDateEdit(calendarPopup=True)
        self.date_edit.setDisplayFormat("yyyy-MM-dd")
        self.date_edit.setDate(QDate.currentDate())
        self.priority_cb = QComboBox()
        self.priority_cb.addItems(PRIORIDADES)
        self.status_cb = QComboBox()
        self.status_cb.addItems(STATUS)

        form = QFormLayout()
        form.addRow("Título*", self.title_edit)
        form.addRow("Descrição", self.desc_edit)
        form.addRow("Prazo", self.date_edit)
        form.addRow("Prioridade*", self.priority_cb)
        form.addRow("Status*", self.status_cb)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

        if task:
            self.title_edit.setText(task.get("title", ""))
            self.desc_edit.setPlainText(task.get("description", ""))
            if task.get("due_date"):
                y, m, d = map(int, task["due_date"].split("-"))
                self.date_edit.setDate(QDate(y, m, d))
            self.priority_cb.setCurrentText(task.get("priority", PRIORIDADES[0]))
            self.status_cb.setCurrentText(task.get("status", STATUS[0]))

    def get_data(self) -> dict:
        title = self.title_edit.text().strip()
        if not title:
            QMessageBox.warning(self, "Validação", "O título é obrigatório.")
            return {}
        due = self.date_edit.date().toString("yyyy-MM-dd")
        return {
            "title": title,
            "description": self.desc_edit.toPlainText().strip(),
            "due_date": due,
            "priority": self.priority_cb.currentText(),
            "status": self.status_cb.currentText(),
        }


# ---------- Janela Principal ----------

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(980, 600)

        # Modelo (QSqlTableModel) + Tabela
        self.model = QSqlTableModel(self)
        self.model.setTable("tasks")
        self.model.setEditStrategy(QSqlTableModel.OnFieldChange)
        self.model.select()

        self.model.setHeaderData(0, Qt.Horizontal, "ID")
        self.model.setHeaderData(1, Qt.Horizontal, "Título")
        self.model.setHeaderData(2, Qt.Horizontal, "Descrição")
        self.model.setHeaderData(3, Qt.Horizontal, "Prazo")
        self.model.setHeaderData(4, Qt.Horizontal, "Prioridade")
        self.model.setHeaderData(5, Qt.Horizontal, "Status")
        self.model.setHeaderData(6, Qt.Horizontal, "Criada em")

        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.setSelectionMode(QTableView.SingleSelection)
        self.table.setSortingEnabled(True)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnHidden(0, True)  # oculta ID

        # Barra de ferramentas / filtros
        toolbar = QToolBar("Ações")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        act_add = QAction("Adicionar", self)
        act_add.triggered.connect(self.add_task)
        toolbar.addAction(act_add)

        act_edit = QAction("Editar", self)
        act_edit.triggered.connect(self.edit_task)
        toolbar.addAction(act_edit)

        act_del = QAction("Excluir", self)
        act_del.triggered.connect(self.delete_task)
        toolbar.addAction(act_del)

        act_done = QAction("Marcar concluída", self)
        act_done.triggered.connect(self.mark_done)
        toolbar.addAction(act_done)

        toolbar.addSeparator()

        self.status_filter = QComboBox()
        self.status_filter.addItem("Status: Todos", userData=None)
        for s in STATUS:
            self.status_filter.addItem(f"Status: {s}", userData=s)
        self.status_filter.currentIndexChanged.connect(self.apply_filters)
        toolbar.addWidget(self.status_filter)

        self.priority_filter = QComboBox()
        self.priority_filter.addItem("Prioridade: Todas", userData=None)
        for p in PRIORIDADES:
            self.priority_filter.addItem(f"Prioridade: {p}", userData=p)
        self.priority_filter.currentIndexChanged.connect(self.apply_filters)
        toolbar.addWidget(self.priority_filter)

        toolbar.addSeparator()

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Buscar por título/descrição…")
        self.search_edit.textChanged.connect(self.apply_filters)
        toolbar.addWidget(self.search_edit)

        # Botão exportar CSV
        toolbar.addSeparator()
        act_export = QAction("Exportar CSV", self)
        act_export.triggered.connect(self.export_csv)
        toolbar.addAction(act_export)

        # Layout central
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.addWidget(self.table)
        self.setCentralWidget(central)

        self.apply_filters()

    # --------- Utilidades ---------

    def selected_row_id(self) -> int | None:
        indexes = self.table.selectionModel().selectedRows()
        if not indexes:
            return None
        row = indexes[0].row()
        return int(self.model.data(self.model.index(row, 0)))

    def refresh(self):
        self.model.select()
        self.apply_filters()

    def build_filter_sql(self) -> str:
        filters = []

        # Filtro de status
        status_val = self.status_filter.currentData()
        if status_val:
            filters.append(f"status = '{status_val}'")

        # Filtro de prioridade
        prio_val = self.priority_filter.currentData()
        if prio_val:
            filters.append(f"priority = '{prio_val}'")

        # Busca (LIKE)
        text = self.search_edit.text().strip().replace("'", "''")
        if text:
            like = f"(title LIKE '%{text}%' OR description LIKE '%{text}%')"
            filters.append(like)

        return " AND ".join(filters)

    def apply_filters(self):
        self.model.setFilter(self.build_filter_sql())
        self.model.select()

    # --------- Ações ---------

    def add_task(self):
        dlg = TaskDialog(self)
        if dlg.exec() == QDialog.Accepted:
            data = dlg.get_data()
            if not data:
                return
            q = QSqlQuery()
            q.prepare("""
                INSERT INTO tasks (title, description, due_date, priority, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
            """)
            q.addBindValue(data["title"])
            q.addBindValue(data["description"])
            q.addBindValue(data["due_date"])
            q.addBindValue(data["priority"])
            q.addBindValue(data["status"])
            q.addBindValue(datetime.now().isoformat(timespec="seconds"))
            if not q.exec():
                QMessageBox.critical(self, "Erro", "Falha ao inserir tarefa.")
            self.refresh()

    def edit_task(self):
        task_id = self.selected_row_id()
        if task_id is None:
            QMessageBox.information(self, "Editar", "Selecione uma tarefa.")
            return

        # Carrega dados atuais
        row_index = self.table.selectionModel().selectedRows()[0].row()
        current = {
            "title": self.model.data(self.model.index(row_index, 1)) or "",
            "description": self.model.data(self.model.index(row_index, 2)) or "",
            "due_date": self.model.data(self.model.index(row_index, 3)) or "",
            "priority": self.model.data(self.model.index(row_index, 4)) or PRIORIDADES[0],
            "status": self.model.data(self.model.index(row_index, 5)) or STATUS[0],
        }

        dlg = TaskDialog(self, current)
        if dlg.exec() == QDialog.Accepted:
            data = dlg.get_data()
            if not data:
                return
            q = QSqlQuery()
            q.prepare("""
                UPDATE tasks
                   SET title=?, description=?, due_date=?, priority=?, status=?
                 WHERE id=?
            """)
            q.addBindValue(data["title"])
            q.addBindValue(data["description"])
            q.addBindValue(data["due_date"])
            q.addBindValue(data["priority"])
            q.addBindValue(data["status"])
            q.addBindValue(task_id)
            if not q.exec():
                QMessageBox.critical(self, "Erro", "Falha ao atualizar tarefa.")
            self.refresh()

    def delete_task(self):
        task_id = self.selected_row_id()
        if task_id is None:
            QMessageBox.information(self, "Excluir", "Selecione uma tarefa.")
            return
        if QMessageBox.question(self, "Confirmação", "Excluir a tarefa selecionada?") != QMessageBox.Yes:
            return
        q = QSqlQuery()
        q.prepare("DELETE FROM tasks WHERE id=?")
        q.addBindValue(task_id)
        if not q.exec():
            QMessageBox.critical(self, "Erro", "Falha ao excluir tarefa.")
        self.refresh()

    def mark_done(self):
        task_id = self.selected_row_id()
        if task_id is None:
            QMessageBox.information(self, "Concluir", "Selecione uma tarefa.")
            return
        q = QSqlQuery()
        q.prepare("UPDATE tasks SET status='Concluída' WHERE id=?")
        q.addBindValue(task_id)
        if not q.exec():
            QMessageBox.critical(self, "Erro", "Falha ao atualizar status.")
        self.refresh()

    def export_csv(self):
        path, _ = QFileDialog.getSaveFileName(self, "Exportar CSV", "tarefas.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            # Aplica filtro atual na seleção
            self.model.select()
            rows = self.model.rowCount()
            cols = self.model.columnCount()

            headers = [self.model.headerData(c, Qt.Horizontal) for c in range(cols)]
            # Remove ID oculto se estiver escondido
            if self.table.isColumnHidden(0):
                headers = headers[1:]

            import csv
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f, delimiter=";")
                writer.writerow(headers)
                for r in range(rows):
                    row_vals = []
                    for c in range(cols):
                        if c == 0 and self.table.isColumnHidden(0):
                            continue
                        val = self.model.data(self.model.index(r, c)) or ""
                        row_vals.append(str(val))
                    writer.writerow(row_vals)
            QMessageBox.information(self, "Exportar", "CSV exportado com sucesso!")
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Falha ao exportar CSV:\n{e}")


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)

    # Cria banco e tabela
    ensure_database(DB_FILE)

    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
