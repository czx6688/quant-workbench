import {useState} from 'react';
import {FileTextOutlined, RobotOutlined, SettingOutlined} from '@ant-design/icons';
import {Tabs} from 'antd';
import type {DatasetSummary} from '../../api/datasets';
import PromptLibrary from './PromptLibrary';
import ResearchAssistant from './ResearchAssistant';
import Services from './Services';

export default function AIWorkbench({snapshot}: {snapshot?: DatasetSummary}) {
  const [active, setActive] = useState('prompts');

  return <Tabs className="ai-workspace" activeKey={active} onChange={setActive} items={[
    {key: 'prompts', label: '研究提示词', icon: <FileTextOutlined aria-hidden="true"/>, children: <PromptLibrary snapshot={snapshot}/>},
    {key: 'assistant', label: '研究助手', icon: <RobotOutlined aria-hidden="true"/>, children: <ResearchAssistant active={active === 'assistant'} openServices={() => setActive('services')}/>},
    {key: 'services', label: '模型服务与 Agent', icon: <SettingOutlined aria-hidden="true"/>, children: <Services/>},
  ]}/>;
}
