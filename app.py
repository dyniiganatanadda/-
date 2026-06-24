import sqlite3
from pathlib import Path
from datetime import datetime

import pandas as pd
import streamlit as st


DB_PATH = Path(__file__).with_name("inventory_web.db")


def connect_db():
    return sqlite3.connect(DB_PATH, check_same_thread=False)


def init_db():
    conn = connect_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS materials (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            qty INTEGER NOT NULL DEFAULT 0,
            target_qty INTEGER NOT NULL DEFAULT 0,
            manager TEXT,
            manager_email TEXT
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            material_id INTEGER NOT NULL,
            action TEXT NOT NULL,
            amount INTEGER NOT NULL,
            before_qty INTEGER NOT NULL,
            after_qty INTEGER NOT NULL,
            operator TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(material_id) REFERENCES materials(id)
        )
    """)

    # 기존 DB가 있을 경우 컬럼 자동 추가
    cur.execute("PRAGMA table_info(materials)")
    material_columns = [row[1] for row in cur.fetchall()]
    if "manager_email" not in material_columns:
        cur.execute("ALTER TABLE materials ADD COLUMN manager_email TEXT")

    cur.execute("SELECT COUNT(*) FROM materials")
    count = cur.fetchone()[0]

    if count == 0:
        sample_data = [
            ("M001", "코팅장갑", 35, 20, "김담당", "manager1@example.com"),
            ("M002", "보안경", 12, 10, "이담당", "manager2@example.com"),
            ("M003", "마스크", 50, 30, "박담당", "manager3@example.com"),
        ]
        cur.executemany(
            """
            INSERT INTO materials
            (code, name, qty, target_qty, manager, manager_email)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            sample_data
        )

    conn.commit()
    conn.close()


def get_materials():
    conn = connect_db()
    df = pd.read_sql_query(
        """
        SELECT
            id,
            code AS 자재코드,
            name AS 자재명,
            qty AS 현재수량,
            target_qty AS 적정재고,
            manager AS 담당자,
            manager_email AS 담당자메일
        FROM materials
        ORDER BY code
        """,
        conn
    )
    conn.close()

    if not df.empty:
        df["상태"] = df.apply(
            lambda row: "알림" if row["현재수량"] <= row["적정재고"] else "정상",
            axis=1
        )

    return df


def get_material_by_code(code):
    conn = connect_db()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT id, code, name, qty, target_qty, manager, manager_email
        FROM materials
        WHERE code = ?
        """,
        (code,)
    )
    row = cur.fetchone()
    conn.close()
    return row


def add_material(code, name, qty, target_qty, manager, manager_email):
    conn = connect_db()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO materials
        (code, name, qty, target_qty, manager, manager_email)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (code, name, qty, target_qty, manager, manager_email)
    )
    conn.commit()
    conn.close()


def update_target_qty(material_id, new_target_qty):
    conn = connect_db()
    cur = conn.cursor()
    cur.execute(
        "UPDATE materials SET target_qty = ? WHERE id = ?",
        (new_target_qty, material_id)
    )
    conn.commit()
    conn.close()


def process_stock(material_id, action, amount, operator):
    conn = connect_db()
    cur = conn.cursor()

    cur.execute(
        """
        SELECT name, qty, target_qty, manager, manager_email
        FROM materials
        WHERE id = ?
        """,
        (material_id,)
    )
    row = cur.fetchone()

    if row is None:
        conn.close()
        raise ValueError("선택한 자재를 찾을 수 없습니다.")

    name, before_qty, target_qty, manager, manager_email = row

    if action == "입고":
        after_qty = before_qty + amount
    else:
        after_qty = before_qty - amount

    if after_qty < 0:
        conn.close()
        raise ValueError("현재 수량보다 많이 출고할 수 없습니다.")

    cur.execute(
        "UPDATE materials SET qty = ? WHERE id = ?",
        (after_qty, material_id)
    )

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur.execute(
        """
        INSERT INTO logs
        (material_id, action, amount, before_qty, after_qty, operator, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (material_id, action, amount, before_qty, after_qty, operator, now)
    )

    conn.commit()
    conn.close()

    alert_needed = action == "출고" and before_qty > target_qty and after_qty <= target_qty

    return {
        "name": name,
        "before_qty": before_qty,
        "after_qty": after_qty,
        "target_qty": target_qty,
        "manager": manager,
        "manager_email": manager_email,
        "operator": operator,
        "alert_needed": alert_needed,
    }


def get_logs(limit=20):
    conn = connect_db()
    df = pd.read_sql_query(
        """
        SELECT
            l.created_at AS 시간,
            m.code AS 자재코드,
            m.name AS 자재명,
            l.action AS 구분,
            l.amount AS 수량,
            l.before_qty AS 변경전,
            l.after_qty AS 변경후,
            l.operator AS 처리자
        FROM logs l
        JOIN materials m ON l.material_id = m.id
        ORDER BY l.id DESC
        LIMIT ?
        """,
        conn,
        params=(limit,)
    )
    conn.close()
    return df


def show_alert_box(materials_df):
    alert_df = materials_df[materials_df["현재수량"] <= materials_df["적정재고"]].copy()

    st.subheader("재고 알림")

    if alert_df.empty:
        st.success("현재 적정재고 이하 자재가 없습니다.")
        return

    for _, row in alert_df.iterrows():
        st.warning(
            f"{row['자재명']} | 현재 {row['현재수량']}개 / 적정 {row['적정재고']}개 | "
            f"담당자: {row['담당자'] or '미지정'}"
        )


init_db()

st.set_page_config(
    page_title="소모품 재고 관리",
    page_icon="📦",
    layout="wide"
)

st.title("📦 소모품 재고 관리 웹앱")
st.caption("자재코드 조회, 적정재고 수정, 입고/출고 처리, 처리자 기록, 재고 알림 기능이 있는 맛보기 버전입니다.")

materials_df = get_materials()

left_col, right_col = st.columns([1.4, 1])

with left_col:
    st.header("현재 재고 현황")

    display_df = materials_df.drop(columns=["id"], errors="ignore")
    st.dataframe(display_df, use_container_width=True, hide_index=True)

    show_alert_box(materials_df)

with right_col:
    st.header("자재코드 조회")

    search_code = st.text_input("조회할 자재코드", placeholder="예: M001")

    if st.button("자재코드 조회", use_container_width=True):
        if not search_code.strip():
            st.error("자재코드를 입력해주세요.")
        else:
            row = get_material_by_code(search_code.strip())
            if row is None:
                st.error("해당 자재코드로 등록된 자재가 없습니다.")
            else:
                material_id, code, name, qty, target_qty, manager, manager_email = row
                status = "알림" if qty <= target_qty else "정상"

                st.session_state["searched_material_id"] = material_id
                st.session_state["searched_code"] = code
                st.session_state["searched_name"] = name
                st.session_state["searched_qty"] = qty
                st.session_state["searched_target_qty"] = target_qty
                st.session_state["searched_manager"] = manager
                st.session_state["searched_manager_email"] = manager_email
                st.session_state["searched_status"] = status

    if "searched_material_id" in st.session_state:
        st.info(
            f"""
            자재코드: {st.session_state['searched_code']}  
            자재명: {st.session_state['searched_name']}  
            현재수량: {st.session_state['searched_qty']}개  
            적정재고: {st.session_state['searched_target_qty']}개  
            담당자: {st.session_state['searched_manager'] or '미지정'}  
            담당자 메일: {st.session_state['searched_manager_email'] or '미지정'}  
            상태: {st.session_state['searched_status']}
            """
        )

        new_target = st.number_input(
            "새 적정재고",
            min_value=0,
            value=int(st.session_state["searched_target_qty"]),
            step=1
        )

        if st.button("적정재고 수정", use_container_width=True):
            update_target_qty(st.session_state["searched_material_id"], int(new_target))
            st.success("적정재고가 수정되었습니다.")
            st.rerun()

st.divider()

tab1, tab2, tab3 = st.tabs(["입고 / 출고 처리", "자재 등록", "입출고 기록"])

with tab1:
    st.header("입고 / 출고 처리")

    if materials_df.empty:
        st.info("등록된 자재가 없습니다.")
    else:
        materials_df["선택표시"] = materials_df["자재코드"] + " | " + materials_df["자재명"]
        selected_label = st.selectbox("자재 선택", materials_df["선택표시"].tolist())
        selected_row = materials_df[materials_df["선택표시"] == selected_label].iloc[0]

        move_col1, move_col2, move_col3 = st.columns(3)

        with move_col1:
            action = st.radio("구분", ["출고", "입고"], horizontal=True)

        with move_col2:
            amount = st.number_input("수량", min_value=1, step=1)

        with move_col3:
            operator = st.text_input("처리자", placeholder="예: 이다인")

        if st.button("처리하기", use_container_width=True):
            if not operator.strip():
                st.error("처리자 이름을 입력해주세요.")
            else:
                try:
                    result = process_stock(
                        int(selected_row["id"]),
                        action,
                        int(amount),
                        operator.strip()
                    )

                    st.success(
                        f"{result['name']} {action} 처리 완료: "
                        f"{result['before_qty']}개 → {result['after_qty']}개"
                    )

                    if result["alert_needed"]:
                        st.warning(
                            f"""
                            재고 알림 발생  
                            {result['name']} 재고가 적정재고 이하로 떨어졌습니다.

                            현재 수량: {result['after_qty']}개  
                            적정 재고: {result['target_qty']}개  
                            담당자: {result['manager'] or '미지정'}  
                            담당자 메일: {result['manager_email'] or '미지정'}  
                            처리자: {result['operator']}
                            """
                        )

                    st.rerun()

                except ValueError as e:
                    st.error(str(e))

with tab2:
    st.header("자재 등록")

    with st.form("add_material_form", clear_on_submit=True):
        code = st.text_input("자재코드", placeholder="예: M004 또는 실제 바코드 번호")
        name = st.text_input("자재명", placeholder="예: 작업복")
        qty = st.number_input("현재수량", min_value=0, step=1)
        target_qty = st.number_input("적정재고", min_value=0, step=1)
        manager = st.text_input("담당자", placeholder="예: 김담당")
        manager_email = st.text_input("담당자 메일", placeholder="예: manager@company.com")

        submitted = st.form_submit_button("자재 등록")

        if submitted:
            if not code.strip() or not name.strip():
                st.error("자재코드와 자재명은 필수입니다.")
            else:
                try:
                    add_material(
                        code.strip(),
                        name.strip(),
                        int(qty),
                        int(target_qty),
                        manager.strip(),
                        manager_email.strip()
                    )
                    st.success(f"{name} 자재가 등록되었습니다.")
                    st.rerun()
                except sqlite3.IntegrityError:
                    st.error("이미 등록된 자재코드입니다.")

with tab3:
    st.header("최근 입출고 기록")

    logs_df = get_logs(30)

    if logs_df.empty:
        st.info("아직 입출고 기록이 없습니다.")
    else:
        st.dataframe(logs_df, use_container_width=True, hide_index=True)

st.caption("※ 메일/Teams/카카오워크 알림은 회사 보안 정책과 계정 설정 확인 후 다음 단계에서 연동할 수 있습니다.")
