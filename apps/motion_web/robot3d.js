import * as THREE from 'three';
import URDFLoader from 'urdf-loader';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';

const poseMode = new URLSearchParams(location.search).get('view') === 'pose';
const mount = document.getElementById(poseMode ? 'ikRobot3d' : 'robot3d');
const status = document.getElementById(poseMode ? 'ikModelStatus' : 'modelStatus');
const names = ['shoulder_pan', 'shoulder_lift', 'elbow_flex', 'wrist_flex', 'wrist_roll'];
let measured = null;
let draft = null;
let robot = null;
let ghost = null;
let renderer = null;
let controls = null;
let dragging = null;
let startX = 0;
let startAngle = 0;
const raycaster = new THREE.Raycaster();
const pointer = new THREE.Vector2();

function showStatus(value) { if (status) status.textContent = value; }
function applyPose(model, degrees, gripper) {
  if (!model || !degrees) return;
  for (const name of names) {
    if (Number.isFinite(degrees[name])) model.setJointValue(name, THREE.MathUtils.degToRad(degrees[name]));
  }
  // The official gripper joint is angular; LeRobot reports 0..100. This is a visual approximation.
  const jaw = model.joints.gripper;
  if (jaw && Number.isFinite(gripper)) {
    const low = jaw.limit.lower, high = jaw.limit.upper;
    if (Number.isFinite(low) && Number.isFinite(high)) {
      jaw.setJointValue(low + (high - low) * THREE.MathUtils.clamp(gripper / 100, 0, 1));
    }
  }
}
function degreesFromState(s, target = false) {
  return Object.fromEntries(s.joints.filter(j => j.name !== 'gripper').map(j =>
    [j.name, target ? j.target_degrees : j.degrees]));
}
function updateState(s) {
  if (!s) return;
  measured = { degrees: degreesFromState(s), gripper: s.joints.find(j => j.name === 'gripper')?.action };
  applyPose(robot, measured.degrees, measured.gripper);
  if (!draft) updateTarget(degreesFromState(s, true), s.joints.find(j => j.name === 'gripper')?.target_action);
}
function updateTarget(degrees, gripper) {
  draft = { degrees, gripper };
  applyPose(ghost, degrees, gripper);
}
window.robotTwin = { updateState, updateTarget };

try {
  if (!mount || !window.WebGL2RenderingContext) throw Error('浏览器不支持 WebGL2');
  const scene = new THREE.Scene();
  scene.background = new THREE.Color('#0b1827');
  const camera = new THREE.PerspectiveCamera(38, 1, .01, 10);
  camera.up.set(0, 0, 1);
  camera.position.set(.52, -.48, .36);
  renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, powerPreference: 'high-performance' });
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.5;
  mount.append(renderer.domElement);
  controls = new OrbitControls(camera, renderer.domElement);
  controls.target.set(.19, 0, .14);
  controls.enableDamping = true;
  controls.minDistance = .26;
  controls.maxDistance = 1.8;
  controls.update();
  scene.add(new THREE.HemisphereLight(0xdceeff, 0x314054, 2.3));
  const keyLight = new THREE.DirectionalLight(0xffffff, 2.6);
  keyLight.position.set(.4, -.5, .9);
  scene.add(keyLight);
  const fill = new THREE.DirectionalLight(0x92c9ff, .8);
  fill.position.set(-.4, .4, .5);
  scene.add(fill);
  const grid = new THREE.GridHelper(.9, 18, 0x49677e, 0x273e52);
  grid.rotation.x = Math.PI / 2;
  grid.position.z = -.005;
  scene.add(grid);
  const floor = new THREE.Mesh(new THREE.CircleGeometry(.45, 72),
    new THREE.MeshStandardMaterial({ color: 0x0b1724, roughness: 1 }));
  floor.position.z = -.008;
  scene.add(floor);

  const resize = () => {
    const width = Math.max(1, mount.clientWidth), height = Math.max(1, mount.clientHeight);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height, false);
  };
  new ResizeObserver(resize).observe(mount);
  resize();
  renderer.setAnimationLoop(() => { controls.update(); renderer.render(scene, camera); });

  const manager = new THREE.LoadingManager();
  manager.onError = url => showStatus(`模型资源加载失败：${url.split('/').pop()}`);
  manager.onLoad = () => {
    if (!robot) return;
    ghost = robot.clone(true);
    ghost.traverse(node => {
      if (!node.isMesh) return;
      node.material = new THREE.MeshStandardMaterial({
        color: 0x80dcef, transparent: true, opacity: .22,
        metalness: .18, roughness: .48, depthWrite: false, side: THREE.DoubleSide,
      });
    });
    scene.add(ghost);
    applyPose(robot, measured?.degrees, measured?.gripper);
    applyPose(ghost, draft?.degrees || measured?.degrees, draft?.gripper ?? measured?.gripper);
    mount.classList.add('ready');
    if (!poseMode) document.getElementById('model3d')?.classList.add('fallback-hidden');
    showStatus('官方 URDF + STL · 彩色为反馈姿态 / 青色为目标预览 · 夹爪开合仅示意');
  };
  const loader = new URDFLoader(manager);
  loader.load('/robot-assets/so101_new_calib.urdf', model => {
    robot = model;
    robot.traverse(node => {
      if (node.isMesh) { node.castShadow = false; node.receiveShadow = false; }
    });
    scene.add(robot);
  }, null, error => { showStatus(`3D 模型加载失败，已保留骨架视图：${error.message}`); });

  const pixel = event => {
    const box = renderer.domElement.getBoundingClientRect();
    pointer.set((event.clientX - box.left) * 2 / box.width - 1,
      -(event.clientY - box.top) * 2 / box.height + 1);
  };
  renderer.domElement.addEventListener('pointerdown', event => {
    if (poseMode || !robot || !window.motionUi) return;
    pixel(event);
    raycaster.setFromCamera(pointer, camera);
    const hit = raycaster.intersectObject(robot, true)[0];
    let node = hit?.object;
    while (node && !node.isURDFJoint) node = node.parent;
    if (!node || !names.includes(node.urdfName)) return;
    dragging = node.urdfName;
    startX = event.clientX;
    startAngle = window.motionUi.getDraftJoint(dragging);
    controls.enabled = false;
    renderer.domElement.setPointerCapture(event.pointerId);
  });
  renderer.domElement.addEventListener('pointermove', event => {
    if (!dragging) return;
    window.motionUi.setDraftJoint(dragging, startAngle + (event.clientX - startX) * .35);
    window.motionUi.refreshDraft();
  });
  const endDrag = () => {
    if (!dragging) return;
    dragging = null;
    controls.enabled = true;
    // Joint manipulation retains the existing release-to-execute interaction.
    window.motionUi.moveJoints();
  };
  renderer.domElement.addEventListener('pointerup', endDrag);
  renderer.domElement.addEventListener('pointercancel', () => { dragging = null; controls.enabled = true; });
} catch (error) {
  showStatus(`3D 模型不可用，保留关节骨架视图：${error.message}`);
  console.error(error);
}
