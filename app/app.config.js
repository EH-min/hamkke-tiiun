// app.json이 기본 설정이다. EAS 클라우드 빌드에서는 git에 없는 google-services.json을 파일 환경 변수 GOOGLE_SERVICES_JSON(EAS에 파일로 등록)으로 받는다.
// 값이 없으면(로컬 빌드) app.json의 ./google-services.json을 그대로 쓴다.
module.exports = ({ config }) => ({
  ...config,
  android: {
    ...config.android,
    googleServicesFile: process.env.GOOGLE_SERVICES_JSON ?? config.android?.googleServicesFile,
  },
});
