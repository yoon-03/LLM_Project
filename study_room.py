import re
from collections import OrderedDict

from database import get_room_contexts, get_room_questions, get_study_documents, get_room_document_metadata
from schemas import PageContent, QuizItem, StudyMaterial
from study_documents import prepare_study_pages


def context_pages(context):
    parts = re.split(r"--- \[(\d+)페이지\] ---\n", context or '')
    return {int(parts[i]):parts[i+1].strip() for i in range(1,len(parts),2)}


def source_location(text, fallback, number):
    match = re.match(r'자료 출처: (.*?) / (\d+)(페이지|파트)', text)
    if match:
        return match.group(1), int(match.group(2))
    return fallback, number


def room_materials(set_id, names=()):
    materials = OrderedDict()
    def ensure(name):
        if name not in materials:
            materials[name] = {'name':name,'pages':{},'questions':[], 'page_count':0,
                               'attempted':0,'graded':0,'correct':0,'important':0,'unknown':0}
        return materials[name]
    for name in names:
        ensure(name)
    contexts = get_room_contexts(set_id)
    parsed = {}
    for context in contexts:
        pages = context_pages(context['context_text'])
        parsed[context['context_text']] = pages
        for number,text in pages.items():
            name,original = source_location(text,context['pdf_name'],number)
            material = ensure(name)
            if len(text) > len(material['pages'].get(original,'')):
                material['pages'][original]=text
    for question in get_room_questions(set_id):
        pages = parsed.get(question['context_text']) or context_pages(question['context_text'])
        text = pages.get(question['source_page'],'')
        name,original = source_location(text,question['pdf_name'],question['source_page'])
        question['source_name']=name
        question['original_page']=original
        material=ensure(name)
        material['questions'].append(question)
        for field,flag in [('attempted','attempted'),('graded','graded'),('correct','is_correct'),
                           ('important','is_starred'),('unknown','is_unknown')]:
            material[field]+=int(bool(question.get(flag)))
    for material in materials.values():
        material['page_count']=max(material['pages'],default=0)
    for metadata in get_room_document_metadata(set_id):
        ensure(metadata['name'])['page_count']=metadata['page_count']
    return list(materials.values())


def pages_for_document(set_id, name, materials=None):
    documents=get_study_documents(set_id)
    document=documents.get(name)
    if document:
        pages=prepare_study_pages([document],1,document.page_count)
        return [PageContent(page_num=p.page_num,text=f'자료 출처: {name} / {p.page_num}{document.unit}\n\n{p.text}') for p in pages]
    materials=materials or room_materials(set_id)
    material=next((m for m in materials if m['name']==name),None)
    if not material or not material['pages']:
        raise ValueError('이 자료의 본문이 저장되지 않았어요. 원본 PDF를 다시 연결해 주세요.')
    return [PageContent(page_num=n,text=text) for n,text in sorted(material['pages'].items())]


def practice_material(questions, summary):
    pages={}
    identities={}
    quizzes=[]
    for question in questions:
        text=context_pages(question.get('context_text','')).get(question['source_page'],'')
        name,number=source_location(text,question['pdf_name'],question['source_page'])
        identity=(name,number,text)
        if identity not in identities:
            key=len(pages)+1
            identities[identity]=key
            if not text.startswith('자료 출처: '):
                text=f'자료 출처: {name} / {number}페이지\n\n{text}'
            pages[key]=text
        quiz=QuizItem(**question).model_copy(update={'source_page':identities[identity]})
        quizzes.append(quiz)
    context='\n\n'.join(f'--- [{n}페이지] ---\n{text}' for n,text in pages.items())
    return StudyMaterial(summary=summary,quizzes=quizzes),pages,context
