# Lucian UX/UI Prompt #039 | MIT License (c) 2026 Seokwoooo | https://lucianlabs.dev/uxui-prompt/#039
from pathlib import Path
from sqlite3 import Error as DatabaseError

import streamlit as st
from openai import APIError
from ai_engine import extract_weak_concepts
from database import get_all_weak_concepts, get_room_id, get_wrong_notes, save_weak_concepts, set_concept_mastered
from study_room import room_materials
from study_quotes import request_quote

_assets=Path(__file__).parent
_tabs=st.components.v2.component('study_concept_tabs',
    html=(_assets/'archive_tabs.html').read_text(encoding='utf-8'),
    css=(_assets/'archive_tabs.css').read_text(encoding='utf-8'),
    js=(_assets/'archive_tabs.js').read_text(encoding='utf-8'))


def render_concepts():
    with st.container(key='room_concepts'):
        st.subheader('복습할 개념')
        set_id=st.session_state.current_set_id
        if set_id is None:
            st.info('학습방에서 오답과 중요 문제를 모아 개념을 정리할 수 있어요.')
            return
        room=get_room_id(set_id)
        notes={q['question_id']:q for q in get_wrong_notes(set_id)}
        materials=room_materials(set_id)
        questions=[q for material in materials for q in material['questions']]
        source_col,action_col=st.columns([2,1],vertical_alignment='bottom')
        source=source_col.selectbox('분석할 문제',['오답과 중요 문제','오답','중요 문제'],key=f'concept_source_{room}')
        targets=[]
        for question in questions:
            wrong=question['id'] in notes
            starred=bool(question['is_starred'])
            use_wrong=source!='중요 문제' and wrong
            use_starred=source!='오답' and starred
            if use_wrong or use_starred:
                target=dict(question)
                target['wrong_count']=notes[question['id']]['wrong_count'] if use_wrong else 0
                target['is_starred']=use_starred
                target['pdf_name']=question['source_name']
                targets.append(target)
        concepts=get_all_weak_concepts(set_id)
        if action_col.button('개념 정리',icon=':material/auto_awesome:',type='primary',width='stretch',disabled=not targets):
            try:
                with st.spinner('이 대화에서 복습할 개념을 정리하고 있어요…'):
                    report=extract_weak_concepts(targets,existing_titles=[c['concept_title'] for c in concepts])
                    existing={c['concept_title'].strip().casefold() for c in concepts}
                    fresh=[]
                    for concept in report.concepts:
                        title=concept.concept_title.strip().casefold()
                        if title not in existing:
                            fresh.append(concept)
                            existing.add(title)
                    count=save_weak_concepts(fresh,set_id=set_id)
            except (APIError,DatabaseError,ValueError):
                st.error('개념을 정리하지 못했어요. 다시 시도해 주세요.')
            else:
                st.toast(f'새 개념 {count}개를 정리했어요.' if count else '추가로 정리할 개념이 없어요.')
                st.rerun()
        st.caption(f'분석 대상 {len(targets)}문항')
        if not concepts:
            st.info('문제를 풀거나 중요 표시한 뒤 개념 정리를 눌러 주세요.')
            return
        complete=sum(bool(c['mastered']) for c in concepts)
        st.progress(complete/len(concepts),text=f'복습 완료 {complete} / {len(concepts)}개')
        current=st.session_state.get(f'concept_filter_{room}','복습 중')
        changed=_tabs(key=f'concept_tabs_{room}',data={'labels':['복습 중','학습 완료'],'label':'개념 상태','selected':current},on_selection_change=lambda:None)
        selected_filter=changed.get('selection') or current
        st.session_state[f'concept_filter_{room}']=selected_filter
        filtered=[c for c in concepts if bool(c['mastered'])==(selected_filter=='학습 완료')]
        if not filtered:
            st.info('이 상태의 개념이 없어요.')
            return
        selected=next((c for c in filtered if c['id']==st.session_state.get(f'concept_selected_{room}')),filtered[0])
        listing,detail=st.columns([1,1.5],gap='large')
        with listing:
            for concept in filtered:
                state='selected' if concept['id']==selected['id'] else 'idle'
                with st.container(key=f"concept_item_{state}_{concept['id']}"):
                    if st.button(concept['concept_title'],key=f"concept_pick_{concept['id']}",type='tertiary',width='stretch'):
                        st.session_state[f'concept_selected_{room}']=concept['id']
                        st.rerun()
                    st.caption(concept['source_type'])
        with detail,st.container(key='concept_detail'):
            st.subheader(selected['concept_title'])
            st.write(selected['summary_explanation'])
            st.markdown('**기억할 내용**')
            for point in selected['key_points']:
                st.markdown(f'- {point}')
            if selected['common_mistake']:
                st.markdown('**헷갈리기 쉬운 부분**')
                st.info(selected['common_mistake'])
            if selected['related_sources']:
                st.caption(selected['related_sources'])
            finish,ask=st.columns(2)
            if finish.button('다시 복습하기' if selected['mastered'] else '학습 완료',icon=':material/check:',width='stretch'):
                set_concept_mastered(selected['id'],not selected['mastered'])
                st.rerun()
            if ask.button('이 개념 질문하기',icon=':material/chat_bubble_outline:',width='stretch'):
                request_quote(selected['concept_title']+'\n'+selected['summary_explanation'])
