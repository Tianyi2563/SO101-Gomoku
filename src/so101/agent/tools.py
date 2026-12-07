"""Function schemas exposed to the multimodal agent."""


def schemas():
    definitions = [
        ('get_robot_state','读取最新关节及末端状态',{},[]),
        ('observe_scene','获取本轮腕部画面的视觉描述',{},[]),
        ('list_presets','列出可执行姿态',{},[]),
        ('move_to_pose','执行已有预设姿态',{'name':{'type':'string'}},['name']),
        ('move_tip','沿基座轴小幅移动，cm 限制在 ±2',
         {'axis':{'type':'string','enum':['x','y','z']},
          'cm':{'type':'number','minimum':-2,'maximum':2}},['axis','cm']),
        ('stop_motion','保持当前位置',{},[]),
    ]
    return [{'type':'function','function':{'name':name,'description':description,
            'parameters':{'type':'object','properties':properties,'required':required,
                          'additionalProperties':False}}}
            for name,description,properties,required in definitions]
