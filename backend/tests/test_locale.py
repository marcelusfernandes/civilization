from concurrent.futures import ThreadPoolExecutor

from app.utils.locale import get_language_instruction, get_locale, set_locale, t


def test_worker_uses_english_before_and_after_receiving_a_retired_locale():
    def resolve():
        assert get_locale() == 'en'
        set_locale('zh-CN')
        assert get_locale() == 'en'
        assert get_language_instruction() == 'Please respond in English.'
        assert t('home.removeFile', name='example.txt') == 'Remove example.txt'
        assert t('missing.translation') == 'missing.translation'

    with ThreadPoolExecutor(max_workers=1) as worker:
        worker.submit(resolve).result()
