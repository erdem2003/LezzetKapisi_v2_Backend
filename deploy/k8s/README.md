# GKE Dağıtımı (#F6)

Bu klasör, Lezzet Kapısı v2'nin Kubernetes manifest'lerini içerir. Dosyalar **numara
sırasıyla** uygulanır; numaralar bağımlılık sırasıdır (şema hazır olmadan servis açılmaz).

| Dosya | Ne kurar |
|-------|----------|
| `00-namespace-config.yaml` | `lezzet` namespace + ConfigMap (adresler, sırsız ayarlar) |
| `01-secret.example.yaml` | Secret **şablonu** (gerçek değer yok) + Media için Workload Identity ServiceAccount |
| `10-data.yaml` | PostgreSQL (PostGIS) + Redis cache + Redis queue — *üretimde Cloud SQL / Memorystore tercih edilir* |
| `20-migrate-job.yaml` | dbmate Job — dört veritabanının şeması |
| `30-services.yaml` | 8 mikroservis: Deployment + ClusterIP Service |
| `40-workers.yaml` | 4 worker: Rating · NLP · Mail · Account |
| `50-gateway-ingress.yaml` | NGINX gateway + Ingress (tek açık kapı) |
| `70-hpa.yaml` | Otomatik ölçekleme (servisler CPU ile; worker'lar kuyruk derinliğiyle → **#41**) |

---

## Sıfırdan dağıtım

```bash
PROJE=lezzet-kapisi-v2
BOLGE=europe-west3
REGISTRY=$BOLGE-docker.pkg.dev/$PROJE/lezzet

# 0) Küme + registry (bir kez)
gcloud container clusters create-auto lezzet --region $BOLGE
gcloud artifacts repositories create lezzet --repository-format=docker --location=$BOLGE

# 1) İmajları derle ve gönder (11 imaj: 8 servis + 3 worker + account worker)
for s in auth user business menu media chatbot nlp yolo_food_classification; do
  docker build -f services/$s/Dockerfile -t $REGISTRY/lezzet-$s:v1 .
  docker push $REGISTRY/lezzet-$s:v1
done
for w in rating_worker nlp_worker mail_worker account_worker; do
  docker build -f workers/$w/Dockerfile -t $REGISTRY/lezzet-$w:v1 .
  docker push $REGISTRY/lezzet-$w:v1
done

# 2) Namespace + yapılandırma
kubectl apply -f deploy/k8s/00-namespace-config.yaml

# 3) Sırlar (değerleri kendi kabuğundan ver — dosyaya YAZMA)
#    Tam komut: 01-secret.example.yaml başlığında.
kubectl -n lezzet create secret generic lezzet-secret --from-literal=... 

# 4) Dosyadan gelen yapılandırmalar (imajlara gömülmeyenler)
kubectl -n lezzet create configmap postgres-init      --from-file=deploy/docker/postgres/init/
kubectl -n lezzet create configmap gateway-conf       --from-file=gateway/nginx.conf
kubectl -n lezzet create configmap migrations-auth     --from-file=services/auth/migrations/
kubectl -n lezzet create configmap migrations-user     --from-file=services/user/migrations/
kubectl -n lezzet create configmap migrations-business --from-file=services/business/migrations/
kubectl -n lezzet create configmap migrations-menu     --from-file=services/menu/migrations/

# 5) Veri katmanı + şema
kubectl apply -f deploy/k8s/10-data.yaml
kubectl -n lezzet rollout status statefulset/postgres
kubectl apply -f deploy/k8s/20-migrate-job.yaml
kubectl -n lezzet wait --for=condition=complete job/lezzet-migrate --timeout=180s

# 6) Uygulama (imaj adlarına registry önekini ekleyerek)
sed "s#image: lezzet-#image: $REGISTRY/lezzet-#; s#:latest#:v1#" \
  deploy/k8s/30-services.yaml deploy/k8s/40-workers.yaml | kubectl apply -f -
kubectl apply -f deploy/k8s/50-gateway-ingress.yaml
kubectl apply -f deploy/k8s/70-hpa.yaml

# 7) Doğrula
kubectl -n lezzet get pods
kubectl -n lezzet get ingress
```

Mobil uygulamanın `BuildConfig`'indeki temel adres Ingress'in alan adı olur
(`https://api.lezzetkapisi.com/`) — tek adres, hardcoded IP yok.

---

## Verilmiş kararlar

**Neden ConfigMap ve Secret ayrı.** ConfigMap adresleri (kim kimi nerede bulur),
Secret anahtarları taşır. Adres değiştirmek için sırra dokunmak gerekmiyor.

**Neden hiçbir servisin Service'i dışa açık değil.** Tek giriş Ingress → gateway.
`nginx.conf`'taki `^/[^/]+/internal(/|$)` regex'i internal uçları 404'e çeviriyor;
`shared/internal_auth.py` ikinci katman (küme içinden gelen çağrılar için).
Bir servis yanlışlıkla LoadBalancer tipine dönerse bu iki katman da devre dışı
kalırdı — bu yüzden hepsi ClusterIP.

**Neden GCS için servis hesabı JSON'ı yok.** Workload Identity: kimlik pod'a
otomatik verilir, diskte anahtar dosyası bulunmaz. v1'de `firebase_connect.json`
repoda açıkta duruyordu; v2'de sızacak bir dosya yok.

**Neden worker'ların Service'i yok.** HTTP sunmuyorlar. Onları çağıran kimse yok;
kuyruktan iş çekiyorlar. Service tanımlamak, olmayan bir arayüzü varmış gibi
göstermek olurdu.

**Neden worker HPA'sı kapalı.** Kuyruk derinliği metriği (**#41**, `faz4.md`)
henüz yok; CPU ile ölçeklemek yanlış sinyaldir (worker çoğu zaman bekler, CPU
düşük görünür). Çalışmayan bir HPA'yı açık bırakmak "otomatik ölçekleniyor"
yanılsaması yaratırdı — gerekçesiyle birlikte yorum satırında duruyor.

**Küme içi Postgres/Redis mi, yönetilen mi.** `10-data.yaml` küme içi kurulumu
verir (bütçesiz demo için tek komut). Üretimde Cloud SQL + Memorystore tercih
edilir; fark yalnızca Secret'taki DSN'dir — uygulama kodu değişmez.
