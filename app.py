import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

# ページ設定
st.set_page_config(page_title="宿泊予約分析ダッシュボード", layout="wide")

# --- ユーティリティ関数（グラフの日本語化用） ---
def update_fig_layout(fig, x_title=None, y_title=None, is_currency=False):
    """グラフの表記を日本人向けに調整する関数"""
    y_format = ",.0f" # カンマ区切り
    
    fig.update_layout(
        font=dict(family="Hiragino Sans, Yu Gothic, Meiryo"), # 日本語フォント指定
        xaxis_title=x_title,
        yaxis_title=y_title,
        yaxis=dict(tickformat=y_format), 
        hoverlabel=dict(font_size=12),
        margin=dict(l=20, r=20, t=40, b=20)
    )
    if is_currency:
        fig.update_yaxes(ticksuffix="円")
    return fig

# ------------------------------

st.title('📊 宿泊予約データ分析ダッシュボード')
st.markdown("人数データからの属性判定、および**「未」**ステータスに基づくキャンセル分析を行います。")

# ファイルアップロード
uploaded_file = st.file_uploader("CSVファイルをアップロードしてください", type="csv")

if uploaded_file is not None:
    try:
        # データ読み込み
        try:
            df = pd.read_csv(uploaded_file, skiprows=1, encoding='cp932')
        except:
            df = pd.read_csv(uploaded_file, skiprows=1, encoding='utf-8')

        # --- 前処理 ---
        # カラム名の空白除去
        df.columns = [c.strip() if isinstance(c, str) else c for c in df.columns]

        # 金額列の数値化
        if '合計料金（円）' in df.columns:
            df['sales'] = pd.to_numeric(df['合計料金（円）'].astype(str).str.replace(',', ''), errors='coerce').fillna(0)
        else:
            st.error("エラー: 「合計料金（円）」列が見つかりません。")
            st.stop()
        
        # 日付変換
        date_cols = ['予約受付日', 'チェックイン日', '予約日', 'キャンセル日']
        for col in date_cols:
            if col in df.columns:
                df[col] = pd.to_datetime(df[col].astype(str), errors='coerce')

        # --- 【修正】キャンセルフラグ作成 ---
        # 優先順位: ユーザー指定の「キャンセル種別」列（または「CXL」列）を探す
        cxl_col_candidates = ['キャンセル種別', 'CXL', 'キャンセル区分', 'ステータス']
        target_cxl_col = next((c for c in cxl_col_candidates if c in df.columns), None)

        if target_cxl_col:
            # 全角スペースなどを除去して正規化
            status_series = df[target_cxl_col].astype(str).str.strip().str.replace('　', '')
            # 「未」以外はすべてキャンセル扱い（True）
            df['is_cancel'] = status_series != '未'
            st.success(f"✅ 「{target_cxl_col}」列の値を基準にキャンセル判定しました。（'未'以外をキャンセルとみなします）")
        else:
            # 列が見つからない場合のバックアップ（従来ロジック）
            cond1 = df['キャンセル日'].notna() if 'キャンセル日' in df.columns else False
            cond2 = df['予約種別'].astype(str).str.contains('キャンセル', na=False) if '予約種別' in df.columns else False
            df['is_cancel'] = cond1 | cond2
            st.warning("⚠️ 「キャンセル種別」列が見つからなかったため、キャンセル日などから推定しました。")

        # 有効予約とキャンセル予約に分割
        df_active = df[~df['is_cancel']].copy()
        df_cancel = df[df['is_cancel']].copy()

        # データ診断機能（デバッグ用）
        with st.expander("🔍 判定結果の確認（ここをクリック）"):
            st.write(f"全データ数: {len(df)}件")
            st.write(f"有効予約（未）: {len(df_active)}件")
            st.write(f"キャンセル: {len(df_cancel)}件")
            if target_cxl_col:
                st.write(f"判定に使った列: **{target_cxl_col}**")
                st.write("▼ キャンセルと判定されたデータの例")
                st.dataframe(df_cancel[[target_cxl_col, 'プラン名称', 'sales']].head())

        # リードタイム計算
        booking_col = '予約受付日' if '予約受付日' in df.columns else '予約日'
        if booking_col in df_active.columns and 'チェックイン日' in df_active.columns:
            df_active['lead_time'] = (df_active['チェックイン日'] - df_active[booking_col]).dt.days
        else:
            df_active['lead_time'] = 0

        # 泊数・部屋数・人数の数値化
        num_cols = ['泊数', '部屋数', '大人（男性）人数', '大人（女性）人数', '子供人数']
        for col in num_cols:
            real_col = next((c for c in df.columns if col in c), None)
            if real_col:
                df_active[col] = pd.to_numeric(df_active[real_col], errors='coerce').fillna(0)
                if not df_cancel.empty:
                    df_cancel[col] = pd.to_numeric(df_cancel[real_col], errors='coerce').fillna(0)
            else:
                df_active[col] = 0
        
        # 延べ泊数・総人数・単価
        df_active['total_room_nights'] = df_active['泊数'].replace(0, 1) * df_active['部屋数'].replace(0, 1)
        df_active['total_pax'] = df_active['大人（男性）人数'] + df_active['大人（女性）人数'] + df_active['子供人数']
        df_active['total_pax'] = df_active['total_pax'].replace(0, 1)
        df_active['price_per_person'] = df_active['sales'] / df_active['total_pax']

        # 属性自動判定
        def get_attr(row):
            male = row['大人（男性）人数']
            female = row['大人（女性）人数']
            child = row['子供人数']
            total_adults = male + female
            
            if child > 0: return 'ファミリー'
            if total_adults == 1: return '1名利用'
            if total_adults == 2:
                if male >= 1 and female >= 1: return 'カップル・夫婦'
                if female >= 2: return '女性ペア'
                return '男性ペア'
            if total_adults >= 3: return 'グループ'
            return 'その他'

        df_active['analyzed_attr'] = df_active.apply(get_attr, axis=1)

        # リードタイム区分
        bins = [-99, 3, 14, 30, 60, 90, 999]
        labels = ['直前(0-3日)', '短期(4-14日)', '中期(15-30日)', '長期(31-60日)', '早期(61-90日)', '超早期(91日以上)']
        df_active['lead_cat'] = pd.cut(df_active['lead_time'], bins=bins, labels=labels)

        # --- ダッシュボード表示 ---
        
        tab1, tab2, tab3, tab4, tab5 = st.tabs([
            "📈 全体サマリー", 
            "⏳ リードタイム・属性", 
            "🏆 プラン分析", 
            "⚠️ キャンセル分析", 
            "🌙 連泊・単価分析"
        ])

        # --- Tab 1: 全体サマリー ---
        with tab1:
            total_sales = df_active['sales'].sum()
            count_active = len(df_active)
            count_cancel = len(df_cancel)
            # キャンセル率計算（分母＝有効＋キャンセル）
            total_count = count_active + count_cancel
            cancel_rate = (count_cancel / total_count * 100) if total_count > 0 else 0
            
            adr = total_sales / df_active['total_room_nights'].sum() if df_active['total_room_nights'].sum() > 0 else 0

            col1, col2, col3, col4 = st.columns(4)
            col1.metric("確定売上", f"{total_sales:,.0f}円")
            col2.metric("有効予約数", f"{count_active}件")
            col3.metric("ADR (客室単価)", f"{adr:,.0f}円")
            col4.metric("キャンセル率", f"{cancel_rate:.1f}%")
            
            st.divider()
            
            # 売上推移
            if not df_active.empty:
                daily_sales = df_active.groupby('チェックイン日')['sales'].sum().reset_index()
                fig_daily = px.bar(daily_sales, x='チェックイン日', y='sales', title="日別売上推移")
                fig_daily = update_fig_layout(fig_daily, x_title="日付", y_title="売上金額", is_currency=True)
                fig_daily.update_traces(hovertemplate='%{x}<br>売上: %{y:,.0f}円')
                st.plotly_chart(fig_daily, use_container_width=True)
            else:
                st.warning("有効な予約データがありません。")

        # --- Tab 2: リードタイム・属性 ---
        with tab2:
            if not df_active.empty:
                c1, c2 = st.columns(2)
                with c1:
                    # リードタイム別売上
                    lt_group = df_active.groupby('lead_cat', observed=False)['sales'].sum().reset_index()
                    fig_lt = px.bar(lt_group, x='lead_cat', y='sales', title="リードタイム別 売上")
                    fig_lt = update_fig_layout(fig_lt, x_title="予約タイミング", y_title="売上", is_currency=True)
                    fig_lt.update_traces(hovertemplate='%{x}<br>売上: %{y:,.0f}円')
                    st.plotly_chart(fig_lt, use_container_width=True)
                
                with c2:
                    # 属性別円グラフ
                    attr_counts = df_active['analyzed_attr'].value_counts().reset_index()
                    attr_counts.columns = ['属性', '件数']
                    fig_attr = px.pie(attr_counts, values='件数', names='属性', title="顧客属性（自動判定）")
                    fig_attr.update_traces(textinfo='percent+label', hovertemplate='%{label}<br>%{value}件')
                    st.plotly_chart(fig_attr, use_container_width=True)

                st.subheader("年代 × 属性のクロス集計")
                if '宿泊者年代' in df_active.columns:
                    cross = pd.crosstab(df_active['宿泊者年代'], df_active['analyzed_attr'])
                    st.dataframe(cross.style.background_gradient(cmap='Blues'), use_container_width=True)

        # --- Tab 3: プラン分析 ---
        with tab3:
            if 'プラン名称' in df_active.columns:
                plan_agg = df_active.groupby('プラン名称').agg({
                    'sales': 'sum',
                    'total_room_nights': 'sum',
                    'lead_time': 'count'
                }).reset_index()
                plan_agg['ADR'] = plan_agg['sales'] / plan_agg['total_room_nights']
                plan_agg = plan_agg.sort_values('sales', ascending=False).head(30)
                
                st.dataframe(
                    plan_agg[['プラン名称', 'sales', 'lead_time', 'total_room_nights', 'ADR']],
                    column_config={
                        "プラン名称": st.column_config.TextColumn("プラン名", width="large"),
                        "sales": st.column_config.NumberColumn("売上合計", format="%d円"),
                        "lead_time": st.column_config.NumberColumn("件数", format="%d件"),
                        "total_room_nights": st.column_config.NumberColumn("延べ泊数", format="%d泊"),
                        "ADR": st.column_config.NumberColumn("平均単価(ADR)", format="%d円"),
                    },
                    hide_index=True,
                    use_container_width=True
                )

        # --- Tab 4: キャンセル分析 ---
        with tab4:
            st.markdown("キャンセル種別が「未」**以外**のデータを分析します。")
            
            if len(df_cancel) == 0:
                st.info("キャンセルされたデータはありませんでした。")
            else:
                col_cxl1, col_cxl2 = st.columns(2)
                with col_cxl1:
                    st.metric("キャンセル総数", f"{len(df_cancel)}件")

                with col_cxl2:
                    if 'キャンセル日' in df_cancel.columns and 'チェックイン日' in df_cancel.columns:
                        valid_dates = df_cancel.dropna(subset=['キャンセル日', 'チェックイン日'])
                        if not valid_dates.empty:
                            valid_dates['cancel_lead'] = (valid_dates['チェックイン日'] - valid_dates['キャンセル日']).dt.days
                            valid_dates = valid_dates[valid_dates['cancel_lead'] >= 0]
                            
                            fig_cxl = px.histogram(valid_dates, x='cancel_lead', nbins=20, 
                                                 title="キャンセルリードタイム（何日前にキャンセルされたか）",
                                                 labels={'cancel_lead':'宿泊日までの日数'})
                            fig_cxl = update_fig_layout(fig_cxl, x_title="宿泊日までの日数", y_title="件数")
                            st.plotly_chart(fig_cxl, use_container_width=True)
                        else:
                            st.info("キャンセル日の計算ができませんでした（日付データなし）。")

                # プラン別キャンセル
                cxl_plan = df_cancel['プラン名称'].value_counts().head(10).reset_index()
                cxl_plan.columns = ['プラン名称', '件数']
                fig_cxl_plan = px.bar(cxl_plan, x='件数', y='プラン名称', orientation='h', title="キャンセルが多いプラン TOP10")
                fig_cxl_plan.update_layout(yaxis={'categoryorder':'total ascending'})
                fig_cxl_plan = update_fig_layout(fig_cxl_plan, x_title="キャンセル件数", y_title="")
                st.plotly_chart(fig_cxl_plan, use_container_width=True)

        # --- Tab 5: 連泊・単価分析 ---
        with tab5:
            if not df_active.empty:
                col_stay1, col_stay2 = st.columns(2)
                
                with col_stay1:
                    st.subheader("連泊利用の割合")
                    df_active['stay_type'] = df_active['泊数'].apply(lambda x: '1泊' if x <= 1 else '連泊(2泊以上)')
                    stay_counts = df_active['stay_type'].value_counts().reset_index()
                    stay_counts.columns = ['タイプ', '件数']
                    
                    fig_stay = px.pie(stay_counts, values='件数', names='タイプ', hole=0.4, title="連泊比率")
                    fig_stay.update_traces(textinfo='percent+label', hovertemplate='%{label}<br>%{value}件')
                    st.plotly_chart(fig_stay, use_container_width=True)
                    
                with col_stay2:
                    st.subheader("一人当たり単価の分布")
                    plot_df = df_active[df_active['price_per_person'] < 300000] # 外れ値除外
                    
                    fig_price = px.histogram(plot_df, x='price_per_person', nbins=30, color='analyzed_attr',
                                             title="属性別 一人当たり単価",
                                             labels={'price_per_person':'一人当たり単価', 'analyzed_attr':'属性'})
                    fig_price = update_fig_layout(fig_price, x_title="一人当たり単価", y_title="件数", is_currency=False)
                    fig_price.update_xaxes(tickformat=",.0f", ticksuffix="円")
                    st.plotly_chart(fig_price, use_container_width=True)

    except Exception as e:
        st.error(f"システムエラーが発生しました: {e}")