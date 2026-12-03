import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';
import { collection, doc } from 'firebase/firestore';
import { ref, uploadBytesResumable, type UploadTask } from 'firebase/storage';
import type { UploadedPhoto } from '@/types/api';
import { ApiError } from './api';
import { getFirebaseDb, getFirebaseStorage } from './firebase';

// 06-app.md "업로드 순서". 사진마다 축소(긴 변 1600, JPEG 0.8)·위치 등 사진 정보 제거 → Storage → 끝나면 POST /records.
// 로그에 사진 경로를 남기지 않는다 (AGENTS.md 7).
export type LocalPhoto = { id: string; uri: string; width: number; height: number };

const MAX_SIDE = 1600;
const CONCURRENCY = 3; // 한 장씩은 느리고 5장 한꺼번에는 약한 네트워크에서 실패가 는다
const TRIES = 3; // 처음 + 자동 2번 더
// 전송 바이트가 이만큼 늘지 않으면 그 시도를 끊고 다음 시도로 넘어간다. SDK는 256 KiB 이하 파일을 한 번에 보내고 끝나기 전에는 진행 바이트를 알리지 않아서,
// 작은 사진에는 이 값이 시도 전체의 제한이 된다. 느린 연결에서도 정상 전송이 끊기지 않게 넉넉하게 둔다.
const STALL_MS = 60_000;

/** 진행 중인 업로드를 멈출 때 쓴다. 멈추면 실행 중인 전송을 취소하고 남은 사진은 시작하지 않는다. */
export type UploadControl = { cancelled: boolean; tasks: Set<UploadTask> };
export const newUploadControl = (): UploadControl => ({ cancelled: false, tasks: new Set() });
export function cancelUpload(c: UploadControl): void {
  c.cancelled = true;
  c.tasks.forEach((t) => t.cancel());
}

/** 기록 문서 id. 문서는 만들지 않는다. */
export function newRecordId(uid: string): string {
  return doc(collection(getFirebaseDb()!, 'users', uid, 'records')).id;
}

// 다시 저장하면 사진 정보(EXIF)가 빠진다. 방향은 manipulator가 반영한다.
// 불러올 때부터 긴 변을 MAX_SIDE로 제한한다. 8000px대 원본 3장을 한꺼번에 풀면 저사양 기기에서 메모리가 모자라 앱이 종료될 수 있다.
async function shrink(p: LocalPhoto): Promise<string> {
  const ctx = ImageManipulator.manipulate(p.uri, { maxWidth: MAX_SIDE, maxHeight: MAX_SIDE });
  if (Math.max(p.width, p.height) > MAX_SIDE) ctx.resize(p.width >= p.height ? { width: MAX_SIDE } : { height: MAX_SIDE });
  const image = await ctx.renderAsync();
  return (await image.saveAsync({ format: SaveFormat.JPEG, compress: 0.8 })).uri;
}

async function uploadOne(uid: string, rid: string, p: LocalPhoto, ctl: UploadControl): Promise<UploadedPhoto | null> {
  const storage = getFirebaseStorage();
  if (!storage) return null;
  try {
    const blob = await (await fetch(await shrink(p))).blob();
    for (let i = 0; i < TRIES && !ctl.cancelled; i++) {
      // 다시 시도할 때는 새 photo_id(새 경로)로 올린다. Storage 규칙이 같은 경로 덮어쓰기를 막는다.
      const photo_id = `p_${Math.random().toString(16).slice(2, 10)}`;
      const path = `users/${uid}/records/${rid}/${photo_id}.jpg`;
      const task = uploadBytesResumable(ref(storage, path), blob, { contentType: 'image/jpeg' });
      ctl.tasks.add(task);
      if (ctl.cancelled) task.cancel();
      // SDK의 재시도 시간 제한은 진행 중인 요청을 끊지 못한다. 전송 바이트가 STALL_MS 동안 늘지 않으면 이 시도를 직접 끝낸다.
      // task.cancel()은 인증 토큰을 못 받는 등의 경우 완료·오류 콜백을 부르지 않아서, 타이머가 만료되면 SDK 콜백과 별개로 대기를 끝낸다.
      let timer: ReturnType<typeof setTimeout> | undefined;
      let unsubscribe: (() => void) | undefined;
      try {
        await new Promise<void>((resolve, reject) => {
          let sent = 0;
          const arm = () => {
            clearTimeout(timer);
            timer = setTimeout(() => {
              task.cancel();
              reject(new Error('stalled'));
            }, STALL_MS);
          };
          arm();
          unsubscribe = task.on(
            'state_changed',
            (s) => {
              if (s.bytesTransferred > sent) {
                sent = s.bytesTransferred;
                arm();
              }
            },
            reject,
            () => resolve(),
          );
        });
        return { photo_id, path };
      } catch {
        // 다음 시도 (취소되면 반복 조건에서 멈춘다)
      } finally {
        clearTimeout(timer);
        unsubscribe?.();
        ctl.tasks.delete(task);
      }
    }
  } catch {
    // 축소·읽기 실패
  }
  return null;
}

/** 사진들을 2~3장씩 동시에 올린다. 올라간 것만 (로컬 id → 업로드 결과)로 돌려준다. onDone은 한 장이 올라갈 때마다 불린다. */
export async function uploadPhotos(uid: string, rid: string, photos: LocalPhoto[], onDone: () => void, ctl: UploadControl): Promise<Map<string, UploadedPhoto>> {
  const out = new Map<string, UploadedPhoto>();
  let next = 0;
  const worker = async () => {
    while (next < photos.length && !ctl.cancelled) {
      const p = photos[next++];
      const r = await uploadOne(uid, rid, p, ctl);
      if (r) {
        out.set(p.id, r);
        onDone();
      }
    }
  };
  await Promise.all(Array.from({ length: Math.min(CONCURRENCY, photos.length) }, worker));
  return out;
}

/**
 * POST /records. 연결 문제나 서버 오류는 자동으로 2번 더 시도하고, 4xx는 다시 보내도 같아서 바로 던진다.
 * 결과를 알 수 없이 끝난 시도(연결 끊김, 5xx)가 있으면 onUncertain을 부른다. 그 요청은 서버에서 기록을 만들었을 수 있다.
 */
export async function postRecord(send: () => Promise<unknown>, onUncertain?: () => void): Promise<void> {
  let last: unknown;
  for (let i = 0; i < TRIES; i++) {
    try {
      await send();
      return;
    } catch (e) {
      last = e;
      if (e instanceof ApiError && e.status >= 400 && e.status < 500) throw e;
      onUncertain?.();
    }
  }
  throw last;
}
