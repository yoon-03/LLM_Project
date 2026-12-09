import streamlit as st
from database import get_study_documents, toggle_star_question
from study_room import room_materials
from study_views import open_attachment


def render_archive(start_practice, request_generation):
    with st.container(key='room_materials'):
        st.subheader('이 대화의 자료')
        set_id=st.session_state.current_set_id
        if set_id is None:
            st.info('PDF를 올린 학습방에서 자료와 학습 기록을 볼 수 있어요.')
            return
        materials=room_materials(set_id, st.session_state.current_attachments)
        query=st.text_input('자료 검색',placeholder='이 대화에 올린 자료 찾기',
                            label_visibility='collapsed',key='room_material_search').strip().casefold()
        materials=[m for m in materials if query in m['name'].casefold()]
        if not materials:
            st.info('검색한 자료가 없어요.')
            return
        selected_name=st.session_state.get('room_selected_document')
        selected=next((m for m in materials if m['name']==selected_name),materials[0])
        st.caption(f'첨부 자료 {len(materials)}개')
        listing,detail=st.columns([1,1.25],gap='large')
        with listing:
            for index,material in enumerate(materials):
                count=len(material['questions'])
                state='selected' if material['name']==selected['name'] else 'idle'
                with st.container(key=f'room_pdf_{state}_{index}'):
                    if st.button(material['name'],icon=':material/description:',
                                 key=f'room_pdf_select_{index}',type='tertiary',width='stretch'):
                        st.session_state.room_selected_document=material['name']
                        st.rerun()
                    st.caption(f"{material['page_count']}페이지 / 생성 {count}문항 / 중요 {material['important']}문항")
                    if count:
                        st.progress(material['attempted']/count,
                                    text=f"풀이 진행 {material['attempted']} / {count}")
                    else:
                        st.caption('아직 생성된 문제가 없어요.')
        with detail,st.container(key='room_document_detail'):
            st.caption('선택한 자료')
            st.markdown(f"### {selected['name']}")
            count=len(selected['questions'])
            st.html(f'''<div class="material-stats">
              <div><strong>{selected['attempted']} / {count}</strong><span>풀어본 문제</span></div>
              <div><strong>{selected['correct']} / {selected['graded']}</strong><span>채점된 문제 중 정답</span></div>
              <div><strong>{selected['unknown']}</strong><span>모르겠음</span></div>
            </div>''')
            open_col,generate_col=st.columns(2)
            if open_col.button('PDF 열기',icon=':material/open_in_new:',width='stretch'):
                open_attachment(selected['name'],{},get_study_documents(set_id))
            if generate_col.button('이 자료로 문제 생성',icon=':material/auto_awesome:',type='primary',width='stretch'):
                request_generation(selected['name'])
            important=[q for q in selected['questions'] if q['is_starred']]
            st.markdown(f"**중요 표시한 문제 {len(important)}개**")
            if important:
                if st.button('중요 문제 풀기',icon=':material/play_arrow:',width='stretch'):
                    start_practice(important)
                for question in important:
                    with st.expander(question['question']):
                        st.caption(f"{selected['name']} / 원본 {question['original_page']}페이지")
                        st.write(question['explanation'])
                        if st.button('중요 표시 해제',key=f"room_unstar_{question['id']}",type='tertiary'):
                            toggle_star_question(question['id'])
                            st.rerun()
            else:
                st.caption('문제를 풀면서 저장한 항목이 여기에 모여요.')
