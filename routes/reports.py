import io
import logging
from flask import Blueprint, request, jsonify, send_file
from openpyxl import Workbook
from utils.api_response import APIResponse
from openpyxl.styles import Font, PatternFill, Alignment

from models.bom import BOM
from models.product import Product
# 配置日志
logger = logging.getLogger(__name__)

reports_bp = Blueprint('reports', __name__)

@reports_bp.route('/reports/bom/export', methods=['GET'])
def export_bom_excel():
    """导出BOM数据为Excel格式"""
    try:
        product_id = request.args.get('product_id', type=int)

        # 一次查询拿到 BOM 数据（含产品与物料信息），避免逐产品 N+1
        all_bom_items = BOM.get_all_bom_items(product_id)

        bom_data = []
        
        for item in all_bom_items:
            # 只有当产品有BOM项时才添加到导出数据
            bom_data.append({
                '产品SKU': item['product_sku'],
                '产品名称': item['product_name'],
                '物料SKU': item['material_sku'],
                '物料名称': item['material_name'],
                '所需数量': float(item['quantity_required']),
                '单位': item.get('unit', '个'),
                '单价': float(item.get('material_price', 0)),
                '小计': float(item.get('item_cost', 0))
            })
        
        # 创建Excel工作簿
        wb = Workbook()
        ws = wb.active
        ws.title = "BOM报表"
        
        # 设置标题样式
        header_font = Font(bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
        header_alignment = Alignment(horizontal="center", vertical="center")
        
        # 添加表头
        headers = ['产品SKU', '产品名称', '物料SKU', '物料名称', '所需数量', '单位', '单价', '小计']
        ws.append(headers)
        
        # 设置标题行样式
        for cell in ws[1]:
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = header_alignment
        
        # 添加数据行
        for row_data in bom_data:
            ws.append([
                row_data['产品SKU'],
                row_data['产品名称'],
                row_data['物料SKU'],
                row_data['物料名称'],
                row_data['所需数量'],
                row_data['单位'],
                row_data['单价'],
                row_data['小计']
            ])
        
        # 自动调整列宽
        for column in ws.columns:
            max_length = 0
            column_letter = column[0].column_letter
            for cell in column:
                try:
                    if len(str(cell.value)) > max_length:
                        max_length = len(str(cell.value))
                except:
                    pass
            adjusted_width = (max_length + 2)
            ws.column_dimensions[column_letter].width = min(adjusted_width, 50)
        
        # 保存到内存
        output = io.BytesIO()
        wb.save(output)
        output.seek(0)
        
        if product_id and all_bom_items:
            safe_sku = str(all_bom_items[0].get('product_sku', f'product_{product_id}')).strip().replace(' ', '_') or f'product_{product_id}'
            filename = f'bom_report_{safe_sku}.xlsx'
        else:
            filename = 'bom_report_all.xlsx'

        return send_file(
            output,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=filename
        )
    except Exception as e:
        logger.error("导出BOM Excel报表时出错: %s", str(e), exc_info=True)
        return APIResponse.internal_error('导出BOM报表失败')

@reports_bp.route('/reports/material-requirements', methods=['GET'])
def get_material_requirements():
    """生成物料需求计划报表"""
    try:
        # 一次查询拿到全部 BOM 明细，直接按物料聚合
        all_bom_items = BOM.get_all_bom_items()
        material_requirements = {}
        
        for item in all_bom_items:
            material_id = item['material_id']
            material_sku = item['material_sku']
            material_name = item['material_name']
            required_quantity = float(item['quantity_required'])
            unit = item.get('unit', '个')
            
            if material_id not in material_requirements:
                material_requirements[material_id] = {
                    '物料SKU': material_sku,
                    '物料名称': material_name,
                    '单位': unit,
                    '总需求数量': 0,
                    '当前库存': float(item.get('current_stock', 0)),
                    '缺货数量': 0
                }
            
            material_requirements[material_id]['总需求数量'] += required_quantity
            material_requirements[material_id]['缺货数量'] = max(
                material_requirements[material_id]['总需求数量'] - 
                material_requirements[material_id]['当前库存'], 
                0
            )
        
        # 转换为列表并排序
        result = list(material_requirements.values())
        result.sort(key=lambda x: x['缺货数量'], reverse=True)
        
        return APIResponse.success(data=result, message='生成物料需求计划报表成功')
    except Exception as e:
        logger.error("生成物料需求计划报表时出错: %s", str(e), exc_info=True)
        return APIResponse.internal_error('生成物料需求计划报表失败')

@reports_bp.route('/reports/cost-analysis', methods=['GET'])
def get_cost_analysis():
    """显示成本分析报表"""
    try:
        # 一次查询拿到全部 BOM 明细，一次查询拿到全部产品基本信息
        all_bom_items = BOM.get_all_bom_items()
        products = Product.execute_query(
            'SELECT id, sku, name, quantity FROM products'
        )
        product_map = {p['id']: p for p in products}

        # 按产品聚合 BOM 成本
        cost_by_product = {}
        for item in all_bom_items:
            pid = item['product_id']
            entry = cost_by_product.setdefault(pid, {
                'product': product_map.get(pid, {}),
                'material_count': 0,
                'total_cost': 0.0,
            })
            entry['material_count'] += 1
            entry['total_cost'] += float(item.get('item_cost', 0) or 0)

        cost_data = []
        for pid, product in product_map.items():
            entry = cost_by_product.get(pid, {'material_count': 0, 'total_cost': 0.0})
            total_cost = float(entry['total_cost'])
            quantity = float(product.get('quantity', 0) or 0)
            cost_data.append({
                '产品SKU': product.get('sku', ''),
                '产品名称': product.get('name', ''),
                '物料数量': entry['material_count'],
                '总成本': total_cost,
                '单位成本': total_cost if quantity > 0 else 0
            })
        
        # 按总成本排序
        cost_data.sort(key=lambda x: x['总成本'], reverse=True)
        
        return APIResponse.success(data=cost_data, message='生成成本分析报表成功')
    except Exception as e:
        logger.error("生成成本分析报表时出错: %s", str(e), exc_info=True)
        return APIResponse.internal_error('生成成本分析报表失败')

@reports_bp.route('/reports/purchase-list', methods=['GET'])
def get_purchase_list():
    """生成采购清单报表"""
    try:
        # 一次查询拿到全部 BOM 明细，直接按物料聚合
        all_bom_items = BOM.get_all_bom_items()
        material_requirements = {}
        
        for item in all_bom_items:
            material_id = item['material_id']
            material_sku = item['material_sku']
            material_name = item['material_name']
            required_quantity = float(item['quantity_required'])
            unit = item.get('unit', '个')
            current_stock = float(item.get('current_stock', 0))
            material_price = float(item.get('material_price', 0))
            
            if material_id not in material_requirements:
                material_requirements[material_id] = {
                    '物料SKU': material_sku,
                    '物料名称': material_name,
                    '单位': unit,
                    '总需求数量': 0,
                    '当前库存': current_stock,
                    '采购单价': material_price,
                    '缺货数量': 0,
                    '采购金额': 0
                }
            
            material_requirements[material_id]['总需求数量'] += required_quantity
            material_requirements[material_id]['缺货数量'] = max(
                material_requirements[material_id]['总需求数量'] - 
                material_requirements[material_id]['当前库存'], 
                0
            )
            material_requirements[material_id]['采购金额'] = (
                material_requirements[material_id]['缺货数量'] * 
                material_requirements[material_id]['采购单价']
            )
        
        # 过滤出需要采购的物料（缺货数量 > 0）
        purchase_list = [
            item for item in material_requirements.values() 
            if item['缺货数量'] > 0
        ]
        
        # 按采购金额排序
        purchase_list.sort(key=lambda x: x['采购金额'], reverse=True)
        
        return APIResponse.success(data=purchase_list, message='生成采购清单报表成功')
    except Exception as e:
        logger.error("生成采购清单报表时出错: %s", str(e), exc_info=True)
        return APIResponse.internal_error('生成采购清单报表失败')
