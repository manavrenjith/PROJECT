import test from 'node:test';
import assert from 'node:assert/strict';
import { renderToStaticMarkup } from 'react-dom/server';
import { AppProvider } from '../store/AppContext';
import SubjectContext from '../components/SubjectContext';

function installMemoryStorage(initial: Record<string, string> = {}) {
  const store = new Map<string, string>(Object.entries(initial));
  const mockStorage = {
    getItem(key: string) {
      return store.has(key) ? store.get(key)! : null;
    },
    setItem(key: string, value: string) {
      store.set(key, String(value));
    },
    removeItem(key: string) {
      store.delete(key);
    },
    clear() {
      store.clear();
    },
    key(index: number) {
      return Array.from(store.keys())[index] ?? null;
    },
    get length() {
      return store.size;
    },
  };
  (globalThis as unknown as { localStorage: Storage }).localStorage = mockStorage as Storage;
  return store;
}

test('SubjectContext renders No subject chosen when value is null and subject label when set', () => {
  installMemoryStorage();
  const subjects = [
    { id: 'sub-1', code: 'CST201', name: 'Data Structures' },
    { id: 'sub-2', code: 'CST203', name: 'Logic System Design' },
  ];

  const htmlEmpty = renderToStaticMarkup(
    <AppProvider>
      <SubjectContext subjects={subjects} value={null} onChange={() => {}} />
    </AppProvider>
  );
  assert.match(htmlEmpty, /No subject chosen/);
  assert.match(htmlEmpty, /Change/);

  const htmlActive = renderToStaticMarkup(
    <AppProvider>
      <SubjectContext subjects={subjects} value={subjects[0]} onChange={() => {}} />
    </AppProvider>
  );
  assert.match(htmlActive, /CST201 · Data Structures/);
});
