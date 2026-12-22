"""Pytest 共享夹具。

在导入任何项目模块之前设置测试环境，确保使用独立的临时数据库，
避免污染 data/inventory.db。
"""
import os
import tempfile
import sys

# 必须在导入 config / app 之前设置，因为这些模块在导入时读取环境变量
_TEST_DB = os.path.join(tempfile.mkdtemp(prefix='inventory_test_'), 'test_inventory.db')
os.environ['FLASK_CONFIG'] = 'testing'
os.environ['INVENTORY_TEST_DATABASE_PATH'] = _TEST_DB
# 备份目录也指向测试环境，避免测试写入真实 data/backups
_TEST_DATA_DIR = os.path.dirname(_TEST_DB)
os.environ['INVENTORY_DATA_DIR'] = _TEST_DATA_DIR

# 确保项目根目录在 sys.path 中
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import uuid

import pytest  # noqa: E402

from app import create_app  # noqa: E402
from models.product import Product  # noqa: E402
from models.category import Category  # noqa: E402


@pytest.fixture(scope='session')
def app():
    app = create_app('testing')
    app.config['TESTING'] = True
    yield app


@pytest.fixture()
def client(app):
    with app.test_client() as client:
        yield client


@pytest.fixture()
def sample_product(app):
    """创建一个测试产品并返回其字典。"""
    product = Product.create(
        sku=f'TEST-{uuid.uuid4().hex[:8]}', name='测试产品A', quantity=5, min_stock=10,
        unit='个', price=2.5
    )
    return product


@pytest.fixture()
def sample_category(app):
    return Category.create(name=f'测试分类-{uuid.uuid4().hex[:8]}')
