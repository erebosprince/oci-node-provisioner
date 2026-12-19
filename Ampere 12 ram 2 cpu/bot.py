import oci
import os
import time
from dotenv import load_dotenv

import builtins
from datetime import datetime, timedelta, timezone

VN_TZ = timezone(timedelta(hours=7))

def print(*args, **kwargs):
    now = datetime.now(VN_TZ).strftime("%Y-%m-%d %H:%M:%S")
    kwargs.setdefault("flush", True)
    builtins.print(f"[{now}]", *args, **kwargs)



load_dotenv()

# Xử lý khóa riêng tư (đề phòng trường hợp ký tự xuống dòng bị escape thành \n trong Secrets)
private_key = os.getenv("OCI_PRIVATE_KEY", "")
if "\\n" in private_key:
    private_key = private_key.replace("\\n", "\n")

# Setup configuration from environment variables
config = {
    "user": os.getenv("OCI_USER_ID"),
    "key_content": private_key.strip(),
    "fingerprint": os.getenv("OCI_FINGERPRINT"),
    "tenancy": os.getenv("OCI_TENANCY_ID"),
    "region": os.getenv("OCI_REGION")
}

try:
    compute_client = oci.core.ComputeClient(config)
    identity_client = oci.identity.IdentityClient(config)
    print("OCI Authentication Successful. Initializing...")
except Exception as e:
    print(f"Authentication Failed: {e}")
    exit(1)

# Execution parameters
compartment_id = os.getenv("OCI_TENANCY_ID")
subnet_id = os.getenv("OCI_SUBNET_ID")
image_id = os.getenv("OCI_IMAGE_ID")
public_ssh_key = os.getenv("OCI_PUBLIC_SSH_KEY")

# SAFETY CHECK: Verify required secrets are loaded
for var_name, var_val in [
    ("OCI_SUBNET_ID", subnet_id),
    ("OCI_IMAGE_ID", image_id),
    ("OCI_PUBLIC_SSH_KEY", public_ssh_key),
]:
    if not var_val or var_val.strip() == "":
        print(f"CRITICAL ERROR: {var_name} is empty or missing from your secrets!")
        exit(1)

# Tự động lấy danh sách Availability Domains theo đúng region của tài khoản
try:
    ad_response = identity_client.list_availability_domains(compartment_id)
    ads = [ad.name for ad in ad_response.data]
    if not ads:
        print("CRITICAL ERROR: Không tìm thấy Availability Domain nào trong region này.")
        exit(1)
    print(f"Detected Availability Domains: {ads}")
except Exception as e:
    print(f"Failed to fetch Availability Domains: {e}")
    exit(1)

total_attempts = 60

for i in range(1, total_attempts + 1):
    current_ad = ads[(i - 1) % len(ads)]
    print(f"[Attempt {i}/{total_attempts}] Requesting instance in {current_ad}...")

    try:
        request = oci.core.models.LaunchInstanceDetails(
            display_name="FX-Backend-Server",
            compartment_id=compartment_id,
            availability_domain=current_ad,
            shape="VM.Standard.A1.Flex",
            shape_config=oci.core.models.LaunchInstanceShapeConfigDetails(
                ocpus=2,
                memory_in_gbs=12
            ),
            source_details=oci.core.models.InstanceSourceViaImageDetails(
                source_type="image",
                image_id=image_id.strip(),
                boot_volume_size_in_gbs=100
            ),
            create_vnic_details=oci.core.models.CreateVnicDetails(
                subnet_id=subnet_id.strip(),
                assign_public_ip=True,
                assign_private_dns_record=True,
                display_name="forexalertsvnic"
            ),
            metadata={
                "ssh_authorized_keys": str(public_ssh_key).strip()
            }
        )

        response = compute_client.launch_instance(request)
        if response.status == 200:
            print("SUCCESS! Authorized Server creation initialized perfectly.")
            exit(0)

    except oci.exceptions.ServiceError as e:
        if "Out of host capacity" in str(e) or e.status == 500:
            print("-> Capacity Unavailable. Resting 150 seconds...")
        elif e.status == 429:
            print("-> Too Many Requests (Rate limited). Resting 150 seconds...")
        else:
            print(f"-> API Error ({e.status}): {e.message}")

    if i < total_attempts:
        time.sleep(150)
